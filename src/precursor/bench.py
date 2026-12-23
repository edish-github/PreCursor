"""Benchmark cases: who is eligible, and which ones the seed picks. See benchmark/protocol.md."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date

import duckdb

from precursor.config import Config
from precursor.corpus import connect
from precursor.identity import load_aliases, model_family

WINDOW_MONTHS = 36
MIN_COMPLAINTS = 100
MAX_MODEL_YEARS = 10


@dataclass(frozen=True)
class Case:
    action_number: str
    opened: date
    subject: str
    vehicles: tuple[tuple[str, str], ...]  # make, family
    first_year: int
    last_year: int
    components: tuple[str, ...]
    campaigns: tuple[str, ...]
    complaints: int  # for the busiest named model, in the window

    @property
    def window(self) -> tuple[date, date]:
        """First and last visible day used: 36 whole months, ending before the opening month."""
        end = date(self.opened.year, self.opened.month, 1)
        months = end.year * 12 + end.month - 1 - WINDOW_MONTHS
        return date(months // 12, months % 12 + 1, 1), date.fromordinal(end.toordinal() - 1)


def eligible(config: Config) -> list[Case]:
    """Every case that meets rules 1 and 2, in draw order."""
    aliases = load_aliases()
    with connect(config) as con:
        rows = con.execute(
            """SELECT action_number, min(opened), min(subject), min(model_year), max(model_year),
              list(DISTINCT {'make': make, 'model': model}),
              list_sort(list_distinct(flatten(list(components)))),
              list_sort(list_distinct(flatten(list(campaigns))))
            FROM investigation WHERE action_number LIKE 'PE%' AND model_year IS NOT NULL
              AND make IS NOT NULL AND model IS NOT NULL
            GROUP BY action_number
            HAVING min(opened) BETWEEN DATE '2015-01-01' AND DATE '2025-12-31'"""
        ).fetchall()
        cases = []
        for number, opened, subject, first, last, vehicles, components, campaigns in rows:
            named = {(v["make"], model_family(aliases, v["make"], v["model"])[0]) for v in vehicles}
            case = Case(
                number, opened, " ".join((subject or "").split()),
                tuple(sorted((m, f) for m, f in named if f)),
                max(first, last - MAX_MODEL_YEARS + 1), last,
                tuple(components or ()), tuple(campaigns or ()), 0,
            )  # fmt: skip
            count = _busiest(con, case)
            if count >= MIN_COMPLAINTS:
                cases.append(Case(**{**case.__dict__, "complaints": count}))
    return sorted(cases, key=lambda c: _order(config.seed, c.action_number))


def _busiest(con: duckdb.DuckDBPyConnection, case: Case) -> int:
    start, stop = case.window
    counts = dict(
        ((make, family), n)
        for make, family, n in con.execute(
            """SELECT make, family, count(*) FROM incident
            WHERE prod_type = 'V' AND visible_from BETWEEN ? AND ? AND model_year BETWEEN ? AND ?
            GROUP BY ALL""",
            [start, stop, case.first_year, case.last_year],
        ).fetchall()
    )
    return max((counts.get(v, 0) for v in case.vehicles), default=0)


def _order(seed: int, action_number: str) -> str:
    return hashlib.sha256(f"{seed}|{action_number}".encode()).hexdigest()
