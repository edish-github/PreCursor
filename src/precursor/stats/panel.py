"""Monthly counts for every vehicle cohort, and the evidence for each one at each month.

Cohort rules are fixed here, before results: every single model year of a model, and every run of
`cohort_window_years` consecutive model years. A cohort is registered from the first month it has
`cohort_min_complaints` visible complaints of any kind, which says nothing about the mechanism.

The hosted site imports this module, so it must not need the pipeline's libraries.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from precursor.config import Statistics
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
    corrected = correct(log10_e, registered, settings.fdr_q)
    # The evidence gate: a flag also needs enough reports, spread over enough months.
    found = np.concatenate(hits)
    months = np.concatenate(active)
    supported = (found >= settings.min_incidents) & (months >= settings.min_months)
    crossed = log10_e >= -np.log10(settings.alpha)
    return Evidence(
        cohorts, log10_e, seen, found, months, registered,
        corrected & supported, crossed & registered & supported,
    )  # fmt: skip


def expected(panel: Panel, reports: Ints) -> Floats:
    """Reports each vehicle would have at everyone's average rate, by month and model year."""
    total = panel.counts.sum(axis=0)
    out: Floats = panel.counts * (reports.sum(axis=0) / np.maximum(total, 1))
    return out


def correct(log10_e: Floats, registered: NDArray[np.bool_], q: float) -> NDArray[np.bool_]:
    """e-BH at every month, across everything registered by then."""
    months = range(log10_e.shape[1])
    return np.stack([e_bh(log10_e[:, m], registered[:, m], q) for m in months], axis=1)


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
