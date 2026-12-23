"""Find the dates staff wrote into a narrative when they added to it."""

from __future__ import annotations

import re
from datetime import date

UPDATE_MARKER = re.compile(
    r"\bUPDATED?\b(?![^0-9]{0,12}TSB)[^0-9]{0,12}(\d{1,2})\s?[/-]\s?(\d{1,2})\s?[/-]\s?(\d{4}|\d{2})(?!\d)",
    re.IGNORECASE,
)


def update_dates(text: str) -> list[tuple[str, date | None]]:
    """Every "UPDATED <date>" marker as (raw text, date). Date is None when it can't be real."""
    found: list[tuple[str, date | None]] = []
    for match in UPDATE_MARKER.finditer(text):
        month, day, year = (int(g) for g in match.groups())
        if year < 100:
            year += 2000 if year < 50 else 1900
        try:
            found.append((match.group(0), date(year, month, day)))
        except ValueError:
            found.append((match.group(0), None))
    return found
