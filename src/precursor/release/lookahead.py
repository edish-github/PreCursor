"""Did official action follow more often for flagged vehicles? See docs/lookahead-protocol.md.

The protocol was committed before this ran. Nothing here may be tuned to the answer.
"""

from __future__ import annotations

import sqlite3
import zlib
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import yaml
from numpy.typing import NDArray

from precursor.config import ROOT
from precursor.stats.panel import Evidence, Floats, Ints
from precursor.words import Window, as_query

AS_OF = "2024-12"
MODEL_YEARS = (2015, 2027)
SIZE_GROUPS = 10
RESAMPLES, SEED = 2_000, 20261224

Flags = NDArray[np.bool_]


@dataclass(frozen=True)
class Search:
    pattern: str
    official: list[list[str]]  # words that recalls and investigations use for this failure
    evidence: Evidence


@dataclass(frozen=True)
class Pairs:
    """One failure pattern and one model per row."""

    model: Ints
    stratum: Ints  # same pattern, similar number of complaints
    flagged: Flags
    reports: Ints
    before: Flags  # an official record with the pattern's words was already public
    after: Flags  # one became public later

    def only(self, keep: Flags) -> Pairs:
        return Pairs(
            self.model[keep], self.stratum[keep], self.flagged[keep],
            self.reports[keep], self.before[keep], self.after[keep],
        )  # fmt: skip


def look_ahead(window: Window, folder: Path, searches: list[Search]) -> dict[str, Any] | None:
    """None when the window has nothing to compare at the chosen month."""
    look = _month_index(window)
    if not 0 <= look < window.about["months"]:
        return None
    if not any(s.evidence.registered[:, look].any() for s in searches):
        return None
    pairs = _pairs(window, folder, searches, look)
    fresh = pairs.only(~pairs.before)
    by_count = _most_reported(fresh)
    return {
        "as_of": AS_OF,
        "followed_until": window.about["visible_to"],
        "pairs": int(pairs.model.size),
        "flagged": int(pairs.flagged.sum()),
        "already_had_action": {
            "flagged": int((pairs.flagged & pairs.before).sum()),
            "not_flagged": int((~pairs.flagged & pairs.before).sum()),
        },
        "main": compare(fresh),
        "most_reported": compare(by_count),
        "read_by_hand": _readings(window, searches, fresh),
        "protocol": "docs/lookahead-protocol.md",
    }


def _month_index(window: Window) -> int:
    year, month = map(int, AS_OF.split("-"))
    return year * 12 + month - 1 - window.panel.first_month


def _readings(window: Window, searches: list[Search], pairs: Pairs) -> list[dict[str, Any]]:
    """Notes on whether each counted record is about the same fault. Every one must be read."""
    counted = {
        (searches[s // SIZE_GROUPS].pattern, *window.families[m])
        for s, m, keep in zip(pairs.stratum, pairs.model, pairs.flagged & pairs.after, strict=True)
        if keep
    }
    listed = yaml.safe_load((ROOT / "refs" / "lookahead_reading.yaml").read_text())["readings"]
    read = {(r["pattern"], r["make"], r["family"]) for r in listed}
    if counted != read:
        raise ValueError(f"look-ahead notes do not match the result: {sorted(counted ^ read)}")
    notes: list[dict[str, Any]] = listed
    return notes


def _pairs(window: Window, folder: Path, searches: list[Search], look: int) -> Pairs:
    panel = window.panel
    size = panel.counts[:, :, : look + 1].sum(axis=(1, 2))
    index = {f: i for i, f in enumerate(window.families)}
    cohorts = searches[0].evidence.cohorts
    model_of = np.array([index[(c.make, c.family)] for c in cohorts])
    models = np.unique(model_of[searches[0].evidence.registered[:, look]])
    ranks = np.argsort(np.argsort(size[models], kind="stable"), kind="stable")
    group = ranks * SIZE_GROUPS // models.size

    parts = []
    with closing(sqlite3.connect(folder / "official.sqlite")) as con:
        records = _Records(con, index)
        for n, search in enumerate(searches):
            evidence = search.evidence
            hit = np.zeros(len(index), dtype=bool)
            hit[model_of[evidence.corrected[:, : look + 1].any(axis=1)]] = True
            # Single model years do not overlap, so they add up to the model's total.
            single = np.array([c.first_year == c.last_year for c in cohorts])
            reports = np.zeros(len(index), dtype=np.int64)
            np.add.at(reports, model_of[single], evidence.reports[single, look])
            before, after = records.using(search.official)
            parts.append(
                Pairs(models, group + n * SIZE_GROUPS, hit[models], reports[models],
                      before[models], after[models])
            )  # fmt: skip
    return Pairs(
        *(np.concatenate([getattr(p, k) for p in parts]) for k in Pairs.__dataclass_fields__)
    )


class _Records:
    """Official records searchable by word, with the models each one covers."""

    def __init__(self, con: sqlite3.Connection, index: dict[tuple[str, str], int]) -> None:
        self.size = len(index)
        self.day: dict[str, str] = {}
        self.text = sqlite3.connect(":memory:")
        self.text.execute(
            "CREATE VIRTUAL TABLE t USING fts5(number UNINDEXED, text, tokenize='porter unicode61')"
        )
        for number, day, title, text in con.execute("SELECT number, day, title, text FROM action"):
            self.day[number] = day
            body = f"{title} {zlib.decompress(text).decode()}"
            self.text.execute("INSERT INTO t VALUES (?, ?)", [number, body])
        self.covers: dict[str, list[int]] = {}
        for make, family, number in con.execute(
            """SELECT make, family, number FROM covers WHERE EXISTS
              (SELECT 1 FROM json_each(model_years) WHERE value BETWEEN ? AND ?)""",
            MODEL_YEARS,
        ):
            if (make, family) in index:
                self.covers.setdefault(number, []).append(index[(make, family)])

    def using(self, words: list[list[str]]) -> tuple[Flags, Flags]:
        before, after = np.zeros(self.size, dtype=bool), np.zeros(self.size, dtype=bool)
        for (number,) in self.text.execute(
            "SELECT number FROM t WHERE t MATCH ?", [as_query(words)]
        ):
            side = before if self.day[number][:7] <= AS_OF else after
            side[self.covers.get(number, [])] = True
        return before, after


def _most_reported(pairs: Pairs) -> Pairs:
    """The same number of pairs, picked by report count alone."""
    order = np.lexsort((np.arange(pairs.reports.size), -pairs.reports))
    chosen = np.zeros(pairs.reports.size, dtype=bool)
    chosen[order[: int(pairs.flagged.sum())]] = True
    return Pairs(
        pairs.model, pairs.stratum, chosen, pairs.reports, pairs.before, pairs.after
    )  # fmt: skip


def compare(pairs: Pairs) -> dict[str, Any]:
    ones = np.ones(pairs.model.size)
    ratio, similar = _against_similar(pairs, ones)
    rng = np.random.default_rng(SEED)
    models, position = np.unique(pairs.model, return_inverse=True)
    ratios = np.array(
        [
            _against_similar(
                pairs,
                np.bincount(rng.integers(models.size, size=models.size), minlength=models.size)[
                    position
                ].astype(float),
            )[0]
            for _ in range(RESAMPLES)
        ]
    )
    low, high = np.nanpercentile(ratios, [2.5, 97.5])
    return {
        "flagged": int(pairs.flagged.sum()),
        "flagged_followed": int((pairs.flagged & pairs.after).sum()),
        "not_flagged": int((~pairs.flagged).sum()),
        "not_flagged_followed": int((~pairs.flagged & pairs.after).sum()),
        "similar_share": round(float(similar), 4),
        "odds_ratio": round(float(ratio), 2),
        "interval": [round(float(low), 2), round(float(high), 2)],
    }


def _against_similar(pairs: Pairs, weight: Floats) -> tuple[float, float]:
    """Mantel-Haenszel odds ratio, and the unflagged share in strata weighted like the flagged."""

    def total(keep: Flags) -> Floats:
        out: Floats = np.bincount(
            pairs.stratum, weights=weight * keep, minlength=int(pairs.stratum.max()) + 1
        )
        return out

    a, b = total(pairs.flagged & pairs.after), total(pairs.flagged & ~pairs.after)
    c, d = total(~pairs.flagged & pairs.after), total(~pairs.flagged & ~pairs.after)
    n = np.maximum(a + b + c + d, 1)
    below = (b * c / n).sum()
    ratio = (a * d / n).sum() / below if below else float("nan")
    usable = c + d > 0
    flagged = (a + b)[usable]
    share = (flagged * (c[usable] / (c + d)[usable])).sum() / max(flagged.sum(), 1)
    return float(ratio), float(share)
