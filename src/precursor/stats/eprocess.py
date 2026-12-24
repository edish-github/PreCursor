"""Conditional hypergeometric e-process.

Inside one stratum (one month, one model year) we know four totals: T complaints, s of them
reporting the mechanism, n about the cohort, and a in both. If the cohort is no more prone to the
mechanism than comparable vehicles, a follows a hypergeometric law whatever the overall rate is.
Each stratum multiplies the evidence by the likelihood of a under a larger odds ratio, divided by
its likelihood under the null. The null is "odds ratio at most null", and since the likelihood
ratio rises with a, dividing by the boundary value covers every smaller odds ratio too.
"""

from __future__ import annotations

from collections.abc import Sequence
from functools import lru_cache
from math import lgamma

import numpy as np
from numpy.typing import NDArray

Floats = NDArray[np.float64]
Ints = NDArray[np.int64]


@lru_cache(maxsize=4)
def _log_factorials(size: int) -> Floats:
    return np.array([lgamma(k + 1) for k in range(size)])


def log_increments(tables: Ints, null: float, alts: Sequence[float]) -> Floats:
    """log(P_alt(a) / P_null(a)) for each row (T, s, n, a) and alternative.

    A row where the totals leave only one possible value of a says nothing and gives zero.
    """
    total, with_mechanism, cohort, both = tables.T
    low = np.maximum(0, with_mechanism + cohort - total)
    high = np.minimum(cohort, with_mechanism)
    if np.any((both < low) | (both > high)):
        raise ValueError("impossible table: the counts contradict each other")

    # Lay every table's possible values of a end to end, then reduce table by table.
    sizes = high - low + 1
    starts = np.concatenate(([0], np.cumsum(sizes)[:-1]))
    row = np.repeat(np.arange(len(tables)), sizes)
    u = np.arange(sizes.sum()) - starts[row] + low[row]
    n, rest, s = cohort[row], (total - cohort)[row], with_mechanism[row]
    # Rounded up so that similar inputs share one cached table.
    lf = _log_factorials(1 << int(total.max(initial=1) + 1).bit_length())
    weight = -(lf[u] + lf[n - u] + lf[s - u] + lf[rest - s + u])

    def log_likelihood(psi: float) -> Floats:
        terms = weight + u * np.log(psi)
        peak = np.maximum.reduceat(terms, starts)
        spread = np.log(np.add.reduceat(np.exp(terms - peak[row]), starts))
        out: Floats = both * np.log(psi) - peak - spread
        return out

    base = log_likelihood(null)
    out = np.stack([log_likelihood(psi) - base for psi in alts], axis=1)
    out[low == high] = 0.0
    return out


def log10_evidence(cumulative: Floats) -> Floats:
    """Average the alternatives with equal weight. The last axis holds the alternatives."""
    peak = cumulative.max(axis=-1)
    mean = np.exp(cumulative - peak[..., None]).mean(axis=-1)
    mixed: Floats = (peak + np.log(mean)) / np.log(10)
    return mixed


def e_bh(log10_e: Floats, registered: NDArray[np.bool_], q: float) -> NDArray[np.bool_]:
    """Hypotheses kept by e-BH among those registered at this look."""
    keep = np.zeros(log10_e.shape, dtype=bool)
    count = int(registered.sum())
    if count == 0:
        return keep
    values = np.sort(log10_e[registered])[::-1]
    ranks = np.arange(1, count + 1)
    passed = np.nonzero(values >= np.log10(count / (q * ranks)))[0]
    if passed.size:
        keep = registered & (log10_e >= values[passed[-1]])
    return keep
