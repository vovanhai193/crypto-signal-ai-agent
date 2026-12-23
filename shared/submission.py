"""Checking what a model hands in through a submit tool against the tool's
JSON schema, with the repairs seen to be needed in practice."""

from __future__ import annotations

import json
import re


_TYPES = {"string": (str,), "number": (int, float), "integer": (int,), "array": (list,), "object": (dict,)}


def _check(value, spec: dict, path: str, problems: list[str]):
    """Shallow JSON-schema check of one submitted value; returns it, with a
    stringified JSON array/object decoded (some models send those as text)."""
    kind = spec.get("type")
    if kind in ("array", "object") and isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            problems.append(f"{path} (phải là {kind} JSON, không phải chuỗi)")
            return value
    if kind in _TYPES and (not isinstance(value, _TYPES[kind]) or isinstance(value, bool)):
        problems.append(f"{path} (phải là {kind})")
        return value
    if "enum" in spec and value not in spec["enum"]:
        problems.append(f"{path} (phải là một trong {spec['enum']})")
    if kind == "array":
        if len(value) < spec.get("minItems", 0):
            problems.append(f"{path} (cần ít nhất {spec['minItems']} phần tử)")
        item = spec.get("items") or {}
        value = [_check(v, item, f"{path}[{i}]", problems) for i, v in enumerate(value)]
    if kind == "object" and "properties" in spec:
        value = _check_object(value, spec, path, problems)
    return value


def _check_object(args: dict, spec: dict, path: str, problems: list[str]) -> dict:
    out = dict(args)
    for key in spec.get("required", []):
        if key not in args:
            problems.append(f"{path}{key} (thiếu)" if not path else f"{path}.{key} (thiếu)")
    for key, sub in spec["properties"].items():
        if key in args:
            out[key] = _check(args[key], sub, f"{path}.{key}" if path else key, problems)
    return out


def _salvage_tagged_fields(args: dict, spec: dict) -> dict:
    """Seen live (claude-haiku via OpenRouter): the last fields of a long
    submission written as `<field>value</field>` text inside another string
    field instead of as JSON keys. Lift each missing top-level field out of
    such tags (coerced to its schema type) and strip the tags from the host
    string. Fields already present are never overwritten."""
    props = spec["properties"]
    out = dict(args)
    for key, sub in props.items():
        if key in out:
            continue
        pattern = re.compile(rf"<{key}>(.*?)</{key}>", re.DOTALL)
        for host, text in list(out.items()):
            if not isinstance(text, str):
                continue
            m = pattern.search(text)
            if not m:
                continue
            raw = m.group(1).strip()
            value = raw
            if sub.get("type") in ("number", "integer"):
                try:
                    value = float(raw) if sub["type"] == "number" else int(float(raw))
                except ValueError:
                    break
            elif sub.get("type") in ("array", "object"):
                try:
                    value = json.loads(raw)
                except json.JSONDecodeError:
                    break
            out[key] = value
            out[host] = pattern.sub("", text).strip()
            break
    return out


def validate_submission(args, schema: dict) -> tuple[dict | None, list[str]]:
    """(cleaned arguments, []) or (None, problems) for a submit tool call."""
    if not isinstance(args, dict):
        return None, ["(phải là object JSON)"]
    args = _salvage_tagged_fields(args, schema["function"]["parameters"])
    problems: list[str] = []
    cleaned = _check_object(args, schema["function"]["parameters"], "", problems)
    return (None, problems) if problems else (cleaned, [])
