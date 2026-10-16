"""Parsing the portal's values, shared by every tool."""

import re
from datetime import date
from typing import Optional

CONTAINER = re.compile(r"\b([A-Z]{4}\d{7})\b")
LOADING = re.compile(r"(?<![A-Z0-9])((?:20)?\d{2}\s*年?\s*)?([A-Z][A-Z]*)\s*-\s*(\d+)\b")


def day(value) -> Optional[date]:
    """'2026-09-23T15:00:00.000+08:00' → 2026-09-23 (the portal's own day)."""
    text = str(value or "")[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def loading_key(text: str) -> str:
    """'2026United-155', 'United-155', '2026年MT-171', '26MT-171' → 'UNITED-155' / 'MT-171'."""
    m = LOADING.search(str(text or "").upper())
    return f"{m.group(2)}-{int(m.group(3))}" if m else ""


def container_no(text: str) -> str:
    """The first ISO container number (CSGU6408156) in the text, or ''."""
    m = CONTAINER.search(str(text or "").upper())
    return m.group(1) if m else ""
