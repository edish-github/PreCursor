"""Count the ledger's complaints into a panel."""

from __future__ import annotations

from datetime import date

import duckdb
import numpy as np

from precursor.corpus import STUDY
from precursor.stats.panel import Panel


def build_panel(con: duckdb.DuckDBPyConnection, params: dict[str, object]) -> Panel:
    rows = con.execute(
        f"SELECT incident_key, make, family, model_year, visible_from FROM incident WHERE {STUDY}",
        params,
    ).fetchall()
    start, stop = params["start"], params["stop"]
    first_year, last_year = params["first_year"], params["last_year"]
    assert isinstance(start, date) and isinstance(stop, date)  # noqa: S101
    assert isinstance(first_year, int) and isinstance(last_year, int)  # noqa: S101
    families = sorted({(make, family) for _, make, family, _, _ in rows})
    index = {f: i for i, f in enumerate(families)}
    first_month = start.year * 12 + start.month - 1
    months = stop.year * 12 + stop.month - first_month
    counts = np.zeros((len(families), last_year - first_year + 1, months), dtype=np.int64)
    position = {}
    for key, make, family, year, day in rows:
        cell = (
            index[(make, family)],
            year - first_year,
            day.year * 12 + day.month - 1 - first_month,
        )
        position[key] = cell
        counts[cell] += 1
    return Panel(families, first_year, first_month, counts, position)
