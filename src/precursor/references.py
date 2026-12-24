"""Complaints that name another complaint by its NHTSA number.

A match needs the same make. Without that rule most hits are part numbers and bulletin numbers
that happen to look like a complaint number.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import duckdb

# Since the numbering changed in December 2002, every number has eight digits and one vehicle.
NUMBER = r"(?:^|[^\w-])(\d{8})(?:$|[^\w-])"


@dataclass(frozen=True)
class Citation:
    source: str
    source_day: date | None
    target: str
    target_day: date | None


def citations(con: duckdb.DuckDBPyConnection) -> list[Citation]:
    rows = con.execute(
        """WITH named AS (
          SELECT DISTINCT incident_key,
            unnest(regexp_extract_all(replace(text, ' ', '  '), ?, 1)) AS number FROM narrative)
        SELECT a.incident_key, a.visible_from, b.incident_key, b.visible_from
        FROM named JOIN incident a USING (incident_key) JOIN incident b ON b.incident_key = number
        WHERE a.make = b.make AND a.odino <> b.odino AND b.ldate >= DATE '2002-12-15'
        ORDER BY ALL""",
        [NUMBER],
    ).fetchall()
    return [Citation(*r) for r in rows]
