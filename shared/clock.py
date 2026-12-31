"""The trader's clock. Everything stored is UTC; everything shown is Vietnam time."""

from __future__ import annotations

from datetime import timedelta, timezone

VIETNAM = timezone(timedelta(hours=7))
