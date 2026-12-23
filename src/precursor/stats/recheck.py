"""The flag dates again, worked out a second way.

This shares no code with the main test. Counting is done in SQL, the evidence with exact whole
numbers instead of logarithms of gamma functions, and one cohort and month at a time. If both
agree, a mistake in either one is unlikely.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction
from functools import cache
from math import comb, log10

import duckdb

from precursor.config import Statistics
from precursor.corpus import STUDY

Cell = tuple[int, int, int, int]  # all complaints, with the mechanism, in the cohort, both


@dataclass(frozen=True)
class Dates:
    alone: str | None
    corrected: str | None
    peak_log10_e: float


def recheck(
    ledger: duckdb.DuckDBPyConnection,
    scope: dict[str, object],
    counted: list[str],
    settings: Statistics,
) -> dict[tuple[str, str, int, int], Dates]:
    """Dates for every cohort with at least one report, keyed by make, model and model years."""
    totals: dict[tuple[int, str], list[int]] = {}
    own: dict[tuple[str, str], dict[tuple[int, str], tuple[int, int]]] = defaultdict(dict)
    months = [
        m
        for (m,) in ledger.execute(
            "SELECT strftime(unnest(generate_series($start, $stop, INTERVAL 1 MONTH)), '%Y-%m')",
            {k: scope[k] for k in ("start", "stop")},
        ).fetchall()
    ]
    rows = ledger.execute(
        f"""SELECT make, family, model_year, strftime(visible_from, '%Y-%m') AS month,
          count(*), count(*) FILTER (list_contains($counted, incident_key))
        FROM incident WHERE {STUDY} GROUP BY ALL""",
        {**scope, "counted": counted},
    ).fetchall()
    for make, family, year, month, n, a in rows:
        cell = totals.setdefault((year, month), [0, 0])
        cell[0] += n
        cell[1] += a
        own[(make, family)][(year, month)] = (n, a)

    years = range(int(str(scope["first_year"])), int(str(scope["last_year"])) + 1)
    width = settings.cohort_window_years
    spans = [(y, y) for y in years] + [(y, y + width - 1) for y in years if y + width - 1 in years]
    levels: dict[tuple[str, str, int, int], list[tuple[int, int, int, float]]] = {}
    registered = [0] * len(months)
    for vehicle, cells in own.items():
        for first, last in spans:
            history = _history(cells, totals, months, first, last, settings)
            for i, (seen, *_) in enumerate(history):
                registered[i] += seen >= settings.cohort_min_complaints
            if history[-1][1]:
                levels[(*vehicle, first, last)] = history
    return _dates(levels, registered, months, settings)


def _history(
    cells: dict[tuple[int, str], tuple[int, int]],
    totals: dict[tuple[int, str], list[int]],
    months: list[str],
    first: int,
    last: int,
    settings: Statistics,
) -> list[tuple[int, int, int, float]]:
    """For each month: complaints so far, reports so far, months with a report, log10 evidence."""
    seen = reports = active = 0
    evidence = [Fraction(1)] * len(settings.alternatives)
    level, history = 0.0, []
    for month in months:
        here = 0
        for year in range(first, last + 1):
            n, a = cells.get((year, month), (0, 0))
            if n == 0:
                continue
            seen += n
            here += a
            total, with_mechanism = totals[(year, month)]
            if with_mechanism and n < total:
                ratios = _ratios(
                    (total, with_mechanism, n, a),
                    settings.null_odds_ratio,
                    tuple(settings.alternatives),
                )
                evidence = [e * r for e, r in zip(evidence, ratios, strict=True)]
        if here:
            reports += here
            active += 1
        mean = sum(evidence, Fraction(0)) / len(evidence)
        level = _log10(mean)
        history.append((seen, reports, active, level))
    return history


@cache
def _ratios(cell: Cell, null: float, alternatives: tuple[float, ...]) -> tuple[Fraction, ...]:
    total, with_mechanism, n, a = cell
    possible = range(max(0, n + with_mechanism - total), min(n, with_mechanism) + 1)
    if len(possible) == 1:
        return (Fraction(1),) * len(alternatives)
    ways = [comb(n, u) * comb(total - n, with_mechanism - u) for u in possible]

    def likelihood(odds: float) -> Fraction:
        psi = Fraction(odds)
        spread = sum((w * psi**u for w, u in zip(ways, possible, strict=True)), Fraction(0))
        return ways[a - possible[0]] * psi**a / spread

    base = likelihood(null)
    return tuple(likelihood(odds) / base for odds in alternatives)


def _log10(value: Fraction) -> float:
    return log10(value.numerator) - log10(value.denominator)


def _dates(
    levels: dict[tuple[str, str, int, int], list[tuple[int, int, int, float]]],
    registered: list[int],
    months: list[str],
    settings: Statistics,
) -> dict[tuple[str, str, int, int], Dates]:
    alone: dict[tuple[str, str, int, int], str] = {}
    corrected: dict[tuple[str, str, int, int], str] = {}
    for i, month in enumerate(months):
        # Cohorts without a report hold less evidence than any threshold, so they matter only
        # through the number of hypotheses.
        standing = sorted(
            (-h[i][3], key) for key, h in levels.items()
            if h[i][0] >= settings.cohort_min_complaints
        )  # fmt: skip
        accepted = 0
        for rank, (negative, _) in enumerate(standing, 1):
            if 10**-negative >= registered[i] / (settings.fdr_q * rank):
                accepted = rank
        for rank, (negative, key) in enumerate(standing, 1):
            _, reports, active, _ = levels[key][i]
            if reports < settings.min_incidents or active < settings.min_months:
                continue
            if 10**-negative >= 1 / settings.alpha:
                alone.setdefault(key, month)
            if rank <= accepted:
                corrected.setdefault(key, month)
    return {
        key: Dates(alone.get(key), corrected.get(key), max(x[3] for x in history))
        for key, history in levels.items()
    }
