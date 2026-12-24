"""The evidence test, checked against a second implementation and by simulation.

Simulated counts here are statistical simulations, not complaint data.
"""

from __future__ import annotations

import numpy as np
import pytest
from scipy.stats import nchypergeom_fisher

from precursor.config import load_config
from precursor.stats.eprocess import e_bh, log10_evidence, log_increments
from precursor.stats.panel import Panel, evaluate, expected
from precursor.stats.placebo import dispersion

SETTINGS = load_config().statistics
ALTS = SETTINGS.alternatives
SEED = load_config().seed


def random_tables(count: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    total = rng.integers(2, 400, count)
    with_mechanism = rng.integers(0, total + 1)
    cohort = rng.integers(0, total + 1)
    both = rng.hypergeometric(with_mechanism, total - with_mechanism, cohort)
    return np.stack([total, with_mechanism, cohort, both], axis=1)


def test_matches_an_independent_implementation() -> None:
    """SciPy's Fisher noncentral hypergeometric law shares no code with ours."""
    tables = random_tables(200, seed=1)
    ours = log_increments(tables, 2.0, ALTS)
    for row, (total, with_mechanism, cohort, both) in enumerate(tables):
        base = nchypergeom_fisher.logpmf(both, total, with_mechanism, cohort, 2.0)
        for column, psi in enumerate(ALTS):
            other = nchypergeom_fisher.logpmf(both, total, with_mechanism, cohort, psi) - base
            assert ours[row, column] == pytest.approx(other, abs=1e-6)


def test_strata_with_nothing_to_compare_say_nothing() -> None:
    tables = np.array([[10, 0, 4, 0], [10, 10, 4, 4], [10, 3, 10, 3], [10, 3, 0, 0]])
    assert np.all(log_increments(tables, 2.0, ALTS) == 0)


def test_impossible_counts_are_refused() -> None:
    with pytest.raises(ValueError, match="contradict"):
        log_increments(np.array([[10, 3, 4, 5]]), 2.0, ALTS)


@pytest.mark.parametrize("true_odds_ratio", [1.0, 2.0])
def test_false_alarm_rate_stays_under_alpha(true_odds_ratio: float) -> None:
    """AT-12. 10,000 cohorts with no excess, watched for 60 months, at both ends of the null."""
    rng = np.random.default_rng(SEED)
    runs, months = 10_000, 60
    crossed = np.zeros(runs, dtype=bool)
    running = np.zeros((runs, len(ALTS)))
    for _ in range(months):
        total, with_mechanism, cohort = 300, int(rng.integers(1, 12)), int(rng.integers(5, 60))
        low, high = max(0, with_mechanism + cohort - total), min(with_mechanism, cohort)
        support = np.arange(low, high + 1)
        pmf = nchypergeom_fisher.pmf(support, total, with_mechanism, cohort, true_odds_ratio)
        drawn = rng.choice(support, size=runs, p=pmf / pmf.sum())
        possible = np.stack(
            [np.full_like(support, v) for v in (total, with_mechanism, cohort)] + [support], axis=1
        )
        running += log_increments(possible, SETTINGS.null_odds_ratio, ALTS)[drawn - low]
        crossed |= log10_evidence(running) >= -np.log10(SETTINGS.alpha)
    assert crossed.mean() <= SETTINGS.alpha


def test_e_bh_by_hand() -> None:
    """Five hypotheses at q = 0.1: one alone needs E >= 50, two together need E >= 25."""
    registered = np.array([True] * 5)
    assert e_bh(np.log10([49, 1, 1, 1, 1]), registered, 0.1).tolist() == [False] * 5
    assert e_bh(np.log10([51, 1, 1, 1, 1]), registered, 0.1).tolist() == [True] + [False] * 4
    assert e_bh(np.log10([26, 26, 1, 1, 1]), registered, 0.1).tolist() == [True] * 2 + [False] * 3


def test_unregistered_cohorts_are_never_kept_and_never_counted() -> None:
    registered = np.array([True, False])
    assert e_bh(np.log10([11, 1e9]), registered, 0.1).tolist() == [True, False]


def test_a_flag_waits_for_enough_reports_over_enough_months() -> None:
    settings = load_config().statistics
    counts = np.zeros((2, 3, 4), dtype=np.int64)
    counts[0, 0] = 40
    counts[1, 0] = 4000
    reports = np.zeros_like(counts)
    # Overwhelming evidence at once, but the third report only comes in the last month.
    reports[0, 0] = [2, 0, 0, 1]
    panel = Panel([("A", "SMALL"), ("B", "BIG")], 2005, 2005 * 12, counts, {})
    loose = settings.model_copy(update={"null_odds_ratio": 1.0, "alpha": 0.5, "fdr_q": 1.0})
    evidence = evaluate(panel, reports, loose)
    row = next(i for i, c in enumerate(evidence.cohorts) if c.id == "A|SMALL|2005-2005")
    assert evidence.log10_e[row, 0] > np.log10(2)
    assert list(evidence.alone[row]) == [False, False, False, True]
    assert list(evidence.corrected[row]) == [False, False, False, True]


def test_dispersion_is_one_for_random_reports_and_higher_for_clumps() -> None:
    """Simulated counts, not real data."""
    rng = np.random.default_rng(5)
    counts = rng.integers(5, 60, size=(40, 6, 48))
    panel = Panel([("M", str(i)) for i in range(40)], 2000, 24000, counts, {})
    fair = np.zeros_like(counts)
    for y, m in np.ndindex(6, 48):
        fair[:, y, m] = rng.multivariate_hypergeometric(counts[:, y, m], 40)
    found = dispersion(panel, fair)
    assert found["monthly"] == pytest.approx(1, abs=0.05)
    assert found["overall"] == pytest.approx(1, abs=0.25)
    clumped = np.where(rng.random(counts.shape) < 0.1, np.minimum(counts, 20), 0)
    monthly = dispersion(panel, clumped)["monthly"]
    assert monthly is not None and monthly > 3


def test_expected_reports_add_up_to_the_real_total() -> None:
    rng = np.random.default_rng(6)
    counts = rng.integers(1, 30, size=(12, 4, 24))
    reports = rng.binomial(counts, 0.1)
    panel = Panel([("M", str(i)) for i in range(12)], 2000, 24000, counts, {})
    assert expected(panel, reports).sum() == pytest.approx(reports.sum())
