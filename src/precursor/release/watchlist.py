"""What stands out today: every fixed failure pattern tested on every recent complaint.

All patterns and vehicles are corrected together, as one search. The placebo words go through the
same test, so the page can show how often this method flags a vehicle for no reason.
"""

from __future__ import annotations

import json
import sqlite3
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
import yaml
from pydantic import BaseModel, ConfigDict

from precursor.config import ROOT, Config, Statistics
from precursor.release.lookahead import Search, look_ahead
from precursor.stats.panel import Evidence, Ints, correct, evaluate, expected
from precursor.stats.placebo import placebo_words
from precursor.words import Window, as_query, describe, leads

RECENT = 12  # months


class Pattern(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    title: str
    groups: list[list[str]]
    seen_before: bool = False
    official: list[list[str]] | None = None


class Watchlist(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: int
    window: str
    patterns: list[Pattern]


@dataclass(frozen=True)
class Tested:
    rows: Ints
    evidence: Evidence


def load_watchlist() -> Watchlist:
    listed = yaml.safe_load((ROOT / "config" / "watchlist.yaml").read_text())
    return Watchlist.model_validate(listed)


def build_watchlist(config: Config, folder: Path, listed: Watchlist) -> dict[str, Any]:
    window = Window(folder, listed.window)
    found = correct_together(window, [p.groups for p in listed.patterns], config.statistics)
    placebo = correct_together(window, [[[w.lower()]] for w in placebo_words()], config.statistics)
    items = []
    with closing(sqlite3.connect(folder / "official.sqlite")) as official:
        for pattern, tested in zip(listed.patterns, found, strict=True):
            average = expected(window.panel, window.counts(tested.rows))
            for i in leads(tested.evidence, config.statistics.min_incidents):
                if not tested.evidence.corrected[i].any():
                    break  # flagged vehicles come first
                entry = describe(window, tested.evidence, i, tested.rows, average)
                reports = tested.evidence.reports[i]
                entry |= {
                    "pattern": pattern.id,
                    "recent_reports": int(reports[-1] - reports[-1 - RECENT]),
                    "still_flagged": bool(tested.evidence.corrected[i, -1]),
                    "title": pattern.title,
                    "official": _official_matches(official, entry, pattern),
                }
                items.append(entry)
    # Vehicles still drawing reports, with nothing official that uses these words, come first.
    items.sort(key=lambda e: (bool(e["official"]), -e["recent_reports"], -e["log10_e"]))
    searches = [
        Search(p.id, p.official or p.groups, t.evidence)
        for p, t in zip(listed.patterns, found, strict=True)
    ]
    result = {
        "version": listed.version,
        "window": listed.window,
        "visible_to": window.about["visible_to"],
        "searched": window.about["complaints"],
        "tested": sum(int(t.evidence.registered[:, -1].sum()) for t in found),
        "patterns": [
            p.model_dump() | {"matched": int(t.rows.size)}
            for p, t in zip(listed.patterns, found, strict=True)
        ],
        "placebo": {
            "words": placebo_words(),
            "tested": sum(int(t.evidence.registered[:, -1].sum()) for t in placebo),
            "flagged": [
                {"word": word, "make": c.make, "family": c.family}
                for word, t in zip(placebo_words(), placebo, strict=True)
                for i in leads(t.evidence, config.statistics.min_incidents)
                if t.evidence.corrected[i].any()
                for c in [t.evidence.cohorts[i]]
            ],
        },
        "look_ahead": look_ahead(window, folder, searches),
        "items": items,
    }
    (folder / "watchlist.json").write_text(json.dumps(result))
    return {
        "patterns": len(listed.patterns),
        "flagged": len(items),
        "placebo_flagged": len(result["placebo"]["flagged"]),
    }


def correct_together(
    window: Window, searches: list[list[list[str]]], settings: Statistics
) -> list[Tested]:
    """Test each search, then correct across all of them at once."""

    def one(groups: list[list[str]]) -> Tested:
        rows = window.matches(as_query(groups))
        return Tested(rows, evaluate(window.panel, window.counts(rows), settings))

    with ThreadPoolExecutor(4) as pool:
        tested = list(pool.map(one, searches))
    kept = correct(
        np.concatenate([t.evidence.log10_e for t in tested]),
        np.concatenate([t.evidence.registered for t in tested]),
        settings.fdr_q,
    )
    out = []
    for t, corrected in zip(tested, np.split(kept, len(tested)), strict=True):
        e = t.evidence
        supported = (e.reports >= settings.min_incidents) & (e.active_months >= settings.min_months)
        out.append(Tested(t.rows, replace(e, corrected=corrected & supported)))
    return out


def _official_matches(
    con: sqlite3.Connection, vehicle: dict[str, Any], pattern: Pattern
) -> list[dict[str, Any]]:
    """Official records for the vehicle whose text uses the pattern's words. Not a verdict."""
    rows = con.execute(
        """SELECT number, type, day, title, text FROM covers JOIN action USING (number)
        WHERE make = ? AND family = ?
          AND EXISTS (SELECT 1 FROM json_each(model_years) WHERE value BETWEEN ? AND ?)
        ORDER BY day, number""",
        [vehicle["make"], vehicle["family"], vehicle["first_year"], vehicle["last_year"]],
    ).fetchall()
    with closing(sqlite3.connect(":memory:")) as memory:
        memory.execute("CREATE VIRTUAL TABLE t USING fts5(text, tokenize='porter unicode61')")
        memory.executemany(
            "INSERT INTO t(rowid, text) VALUES (?, ?)",
            [(n, f"{row[3]} {zlib.decompress(row[4]).decode()}") for n, row in enumerate(rows)],
        )
        hits = memory.execute(
            "SELECT rowid FROM t WHERE t MATCH ? ORDER BY rowid",
            [as_query(pattern.official or pattern.groups)],
        ).fetchall()
    return [
        {"number": rows[n][0], "type": rows[n][1], "day": rows[n][2],
         "title": rows[n][3],
         "before_flag": rows[n][2][:7] <= vehicle["corrected_month"]}
        for (n,) in hits
    ]  # fmt: skip
