"""How often would vehicles be flagged by luck?

We deal the same number of reports out at random, within each month and model year, so every
vehicle is equally prone to the mechanism. Then we run the identical search and count what it
flags. This is a statistical simulation; no complaint text is involved.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import numpy as np

from precursor.config import Statistics
from precursor.stats.panel import Ints, Panel, evaluate


def deal_at_random(panel: Panel, reports: Ints, rng: np.random.Generator) -> Ints:
    out = np.zeros_like(reports)
    for year, month in np.argwhere(reports.sum(axis=0) > 0):
        out[:, year, month] = rng.multivariate_hypergeometric(
            panel.counts[:, year, month], int(reports[:, year, month].sum())
        )
    return out


def calibrate(
    panel: Panel, reports: Ints, settings: Statistics, *, runs: int, seed: int
) -> dict[str, Any]:
    def once(child: np.random.SeedSequence) -> tuple[int, int, int]:
        dealt = deal_at_random(panel, reports, np.random.default_rng(child))
        evidence = evaluate(panel, dealt, settings)
        return (
            int(evidence.corrected.any(axis=1).sum()),
            int((evidence.alone & evidence.registered).any(axis=1).sum()),
            int(evidence.registered.any(axis=1).sum()),
        )

    with ThreadPoolExecutor(4) as pool:
        results = np.array(list(pool.map(once, np.random.SeedSequence(seed).spawn(runs))))
    return {
        "runs": runs,
        "cohorts": int(results[0, 2]),
        "runs_with_any_flag": int((results[:, 0] > 0).sum()),
        "mean_flags_per_run": float(results[:, 0].mean()),
        "mean_single_test_crossings_per_run": float(results[:, 1].mean()),
    }
