"""What an OpenRouter refusal means, for the scanner and the Trade Reviewer."""

from __future__ import annotations


def out_of_credit(exc: Exception) -> bool:
    """The account or the key has no money left: every further request fails
    too. 402 = no credits; a key at its own limit answers 403 ("Key limit
    exceeded"), which is also the status of a refused prompt, hence the text."""
    status, text = getattr(exc, "status_code", None), str(exc).lower()
    return status == 402 or (status == 403 and ("limit" in text or "credit" in text))
