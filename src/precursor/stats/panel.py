"""Monthly counts for every vehicle cohort, and the evidence for each one at each month.

Cohort rules are fixed here, before results: every single model year of a model, and every run of
`cohort_window_years` consecutive model years. A cohort is registered from the first month it has
`cohort_min_complaints` visible complaints of any kind, which says nothing about the mechanism.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date

import duckdb
import numpy as np
from numpy.typing import NDArray

from precursor.config import Statistics
from precursor.corpus import STUDY
from precursor.stats.eprocess import e_bh, log10_evidence, log_increments

Ints = NDArray[np.int64]
Floats = NDArray[np.float64]


@dataclass(frozen=True)
class Panel:
    """All in-scope complaints as counts by family, model year and visible month."""

    families: list[tuple[str, str]]
    first_year: int
    first_month: int  # months since year 0
    counts: Ints  # family x year x month
    position: dict[str, tuple[int, int, int]]  # incident -> cell

    @property
    def shape(self) -> tuple[int, int, int]:
        f, y, m = self.counts.shape
        return f, y, m

    def month_label(self, index: int) -> str:
        year, month = divmod(self.first_month + index, 12)
        return f"{year:04d}-{month + 1:02d}"

    def count(self, incidents: Collection[str]) -> Ints:
        out = np.zeros(self.shape, dtype=np.int64)
        for key in incidents:
            out[self.position[key]] += 1
        return out


@dataclass(frozen=True)
class Cohort:
    make: str
    family: str
    first_year: int
    last_year: int

    @property
    def id(self) -> str:
        years = f"{self.first_year}-{self.last_year}"
        return f"{self.make}|{self.family}|{years}"


@dataclass(frozen=True)
class Evidence:
    """One mechanism tested on every cohort at every month."""

    cohorts: list[Cohort]
    log10_e: Floats  # cohort x month
    complaints: Ints  # cumulative, cohort x month
    reports: Ints  # cumulative reports of the mechanism, cohort x month
    active_months: Ints  # cumulative months with a new report, cohort x month
    registered: NDArray[np.bool_]
    # Both also need the minimum number of reports and months, and a registered cohort.
    corrected: NDArray[np.bool_]
    alone: NDArray[np.bool_]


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


def evaluate(panel: Panel, reports: Ints, settings: Statistics) -> Evidence:
    # Models that never reach the minimum can't be registered, so only the comparison totals
    # need them. Leaving them out here changes no result.
    large = np.nonzero(panel.counts.sum(axis=(1, 2)) >= settings.cohort_min_complaints)[0]
    cumulative = _increments(panel.counts, reports, settings, large).cumsum(axis=2)
    counts, reports = panel.counts[large], reports[large]
    families = [panel.families[i] for i in large]
    width = settings.cohort_window_years
    years = panel.shape[1]
    spans = [(y, y) for y in range(years)] + [(y, y + width - 1) for y in range(years - width + 1)]

    cohorts, evidence, complaints, hits, active = [], [], [], [], []
    for first, last in spans:
        window = slice(first, last + 1)
        evidence.append(log10_evidence(cumulative[:, window].sum(axis=1)))
        complaints.append(counts[:, window].sum(axis=1).cumsum(axis=1))
        monthly = reports[:, window].sum(axis=1)
        hits.append(monthly.cumsum(axis=1))
        active.append((monthly > 0).cumsum(axis=1))
        cohorts += [
            Cohort(make, family, panel.first_year + first, panel.first_year + last)
            for make, family in families
        ]
    log10_e = np.concatenate(evidence)
    seen = np.concatenate(complaints)
    registered = seen >= settings.cohort_min_complaints
    corrected = np.stack(
        [e_bh(log10_e[:, m], registered[:, m], settings.fdr_q) for m in range(log10_e.shape[1])],
        axis=1,
    )
    # The evidence gate: a flag also needs enough reports, spread over enough months.
    found = np.concatenate(hits)
    months = np.concatenate(active)
    supported = (found >= settings.min_incidents) & (months >= settings.min_months)
    crossed = log10_e >= -np.log10(settings.alpha)
    return Evidence(
        cohorts, log10_e, seen, found, months, registered,
        corrected & supported, crossed & registered & supported,
    )  # fmt: skip


def _increments(counts: Ints, reports: Ints, settings: Statistics, large: Ints) -> Floats:
    total = counts.sum(axis=0)
    with_mechanism = reports.sum(axis=0)
    counts, reports = counts[large], reports[large]
    out = np.zeros((*counts.shape, len(settings.alternatives)))
    informative = (counts > 0) & (with_mechanism > 0) & (counts < total)
    f, y, m = np.nonzero(informative)
    if f.size:
        tables = np.stack([total[y, m], with_mechanism[y, m], counts[f, y, m], reports[f, y, m]], 1)
        unique, back = np.unique(tables, axis=0, return_inverse=True)
        out[f, y, m] = log_increments(unique, settings.null_odds_ratio, settings.alternatives)[back]
    return out


def first_true(flags: NDArray[np.bool_]) -> int | None:
    found = np.nonzero(flags)[0]
    return int(found[0]) if found.size else None
