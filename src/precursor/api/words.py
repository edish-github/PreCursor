"""Test any words on every complaint in a window, with the same statistics as the AI results.

No model is involved. A match means the words appear, not that the failure was confirmed.
"""

from __future__ import annotations

import json
import lzma
import re
import sqlite3
import threading
import zlib
from collections import Counter
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any

import numpy as np
from fastapi import APIRouter, HTTPException, Query

from precursor.api.evidence import NHTSA, segments
from precursor.api.params import Limit, Offset
from precursor.api.store import Store
from precursor.config import Statistics
from precursor.stats.panel import Evidence, Floats, Ints, Panel, evaluate, first_true

MAX_GROUPS, MAX_WORDS = 4, 10
VEHICLES = 20
GROUP = re.compile(r"\w{2,40}(,\w{2,40})*")
CAUTION = (
    "These are word matches, not confirmed reports. The test corrects for every vehicle in this"
    " search, but not for how many searches you try. Try enough and something will stand out by"
    " chance."
)

Groups = Annotated[
    list[Annotated[str, Query(max_length=300)]],
    Query(
        min_length=1,
        max_length=MAX_GROUPS,
        description="Words separated by commas. A complaint needs one word from every group.",
    ),
]


class Window:
    """One packed window, opened on first use."""

    def __init__(self, folder: Path, name: str) -> None:
        self.texts = Store(folder / f"{name}.sqlite")
        self.about = json.loads(self.texts.rows("SELECT value FROM about")[0]["value"])
        # The word index lives in memory. One connection is shared, one query at a time.
        self.lock = threading.Lock()
        self.index = sqlite3.connect(":memory:", check_same_thread=False)
        self.index.deserialize(lzma.decompress((folder / f"{name}.index.xz").read_bytes()))
        with np.load(folder / f"{name}.npz") as stored:
            self.cells = {k: stored[k].astype(np.int64) for k in stored.files}
        a = self.about
        self.families = [(make, family) for make, family in a["families"]]
        first, last = a["model_years"]
        shape = (len(self.families), last - first + 1, a["months"])
        self.panel = Panel(self.families, first, a["first_month"], self._count(shape, None), {})

    def _count(self, shape: tuple[int, int, int], rows: Ints | None) -> Ints:
        at = tuple(self.cells[k] if rows is None else self.cells[k][rows]
                   for k in ("family", "year", "month"))  # fmt: skip
        out = np.zeros(shape, dtype=np.int64)
        np.add.at(out, at, 1)
        return out

    def matches(self, query: str) -> Ints:
        with self.lock:
            found = self.index.execute(
                "SELECT rowid FROM word WHERE word MATCH ?", [query]
            ).fetchall()
        return np.array([r for (r,) in found], dtype=np.int64)

    def counts(self, rows: Ints) -> Ints:
        return self._count(self.panel.shape, rows)

    def labels(self, row: int) -> list[str]:
        ends = self.cells["label_end"]
        start = int(ends[row - 1]) if row else 0
        return [self.about["labels"][i] for i in self.cells["label"][start : int(ends[row])]]

    @lru_cache(maxsize=8)  # noqa: B019 - windows live as long as the server
    def _block(self, number: int) -> list[str]:
        body = self.texts.rows("SELECT body FROM block WHERE number = ?", number)[0]["body"]
        found: list[str] = json.loads(lzma.decompress(body))
        return found

    def text(self, row: int) -> str | None:
        if not self.about["texts"]:
            return None
        number, place = divmod(row, self.about["block"])
        text: str = self._block(number)[place]
        return text


def as_query(groups: list[str]) -> str:
    """Words only, each one quoted, so nothing typed can act as a query."""
    if any(not GROUP.fullmatch(g) or g.count(",") >= MAX_WORDS for g in groups):
        raise HTTPException(422, f"Use up to {MAX_WORDS} plain words, separated by commas.")
    return " AND ".join("(" + " OR ".join(f'"{w}"' for w in g.split(",")) + ")" for g in groups)


def suggest(listed: dict[str, Any], text: str) -> dict[str, list[Any]]:
    """Word groups for a typed sentence, and the words left out. The same stemming as the index."""
    ignored = set(listed["ignored"])
    typed = [w for w in re.findall(r"\w{2,40}", text.lower()) if w not in ignored]
    chosen: list[list[str]] = []
    left_out: list[str] = []
    seen: set[int] = set()
    with closing(sqlite3.connect(":memory:")) as con:
        con.execute("CREATE VIRTUAL TABLE t USING fts5(text, tokenize='porter unicode61')")
        con.executemany(
            "INSERT INTO t(rowid, text) VALUES (?, ?)",
            enumerate(" ".join(g["words"] + g["typed"]) for g in listed["groups"]),
        )
        for word in dict.fromkeys(typed):
            known = {
                r for (r,) in con.execute("SELECT rowid FROM t WHERE t MATCH ?", [f'"{word}"'])
            }
            if known & seen:
                continue
            if len(chosen) == MAX_GROUPS:
                left_out.append(word)
                continue
            seen |= {min(known)} if known else set()
            chosen.append(listed["groups"][min(known)]["words"] if known else [word])
    return {"groups": chosen, "left_out": left_out}


def expected(panel: Panel, reports: Ints) -> Floats:
    """Reports each vehicle would have at everyone's average rate, by month and model year."""
    total = panel.counts.sum(axis=0)
    out: Floats = panel.counts * (reports.sum(axis=0) / np.maximum(total, 1))
    return out


def mark(text: str, query: str) -> list[dict[str, Any]]:
    """The text in pieces, with the matching words marked by the same rules that found them."""
    with closing(sqlite3.connect(":memory:")) as con:
        con.execute("CREATE VIRTUAL TABLE t USING fts5(text, tokenize='porter unicode61')")
        con.execute("INSERT INTO t VALUES (?)", [text])
        row = con.execute(
            "SELECT highlight(t, 0, char(2), char(3)) FROM t WHERE t MATCH ?", [query]
        ).fetchone()
    spans, plain = [], 0
    for piece in re.split("(\x02[^\x03]*\x03)", row[0] if row else text):
        words = piece.strip("\x02\x03")
        if piece.startswith("\x02"):
            spans.append({"start": plain, "stop": plain + len(words)})
        plain += len(words)
    return segments(text, spans)


def router(store: Store, folder: Path) -> APIRouter:
    api = APIRouter(prefix="/word-tests")
    names = sorted(p.stem for p in folder.glob("*.npz"))

    @lru_cache(maxsize=4)
    def window(name: str) -> Window:
        return Window(folder, name)

    def chosen(name: str) -> Window:
        if name not in names:
            raise HTTPException(404, "There is no such set of complaints to search.")
        return window(name)

    @api.get("/windows")
    def list_windows() -> dict[str, Any]:
        hidden = ("families", "labels", "first_month", "months", "block")
        return {
            "items": [
                {"id": n} | {k: v for k, v in window(n).about.items() if k not in hidden}
                for n in names
            ]
        }

    @api.get("/words")
    def words(text: Annotated[str, Query(min_length=2, max_length=300)]) -> dict[str, Any]:
        """Turn a sentence into word groups the visitor can check and change."""
        return suggest(json.loads((folder / "word_groups.json").read_text()), text)

    @api.get("")
    def word_test(group: Groups, window: str = "now") -> dict[str, Any]:
        """Which vehicles stand out for these words, and since when."""
        settings = Statistics.model_validate(store.meta("settings"))
        w = chosen(window)
        rows = w.matches(as_query(group))
        found = {
            "status": "FOUND" if rows.size else "NO_EVIDENCE",
            "basis": "WORDS_ONLY",
            "claim_scope": "EXPLORATORY",
            "caution": CAUTION,
            "window": window,
            "groups": [g.split(",") for g in group],
            "searched": w.about["complaints"],
            "matched": int(rows.size),
            "flagged": 0,
            "vehicles": [],
        }
        if not rows.size:
            return found
        reports = w.counts(rows)
        evidence = evaluate(w.panel, reports, settings)
        leads = _leads(evidence, settings.min_incidents)
        average = expected(w.panel, reports)
        families = {f: i for i, f in enumerate(w.families)}
        return found | {
            "tested": int(evidence.registered[:, -1].sum()),
            "flagged": sum(bool(evidence.corrected[i].any()) for i in leads),
            "vehicles": [
                _vehicle(w, evidence, i, rows, average, families) for i in leads[:VEHICLES]
            ],
        }

    @api.get("/complaints")
    def matching_complaints(
        group: Groups,
        make: Annotated[str, Query(max_length=60)],
        family: Annotated[str, Query(max_length=60)],
        first_year: Annotated[int, Query(ge=1950, le=2100)],
        last_year: Annotated[int, Query(ge=1950, le=2100)],
        window: str = "now",
        limit: Limit = 5,
        offset: Offset = 0,
    ) -> dict[str, Any]:
        """The complaints behind one vehicle's count, oldest first, with the words marked."""
        w = chosen(window)
        query = as_query(group)
        try:
            index = w.families.index((make.upper(), family.upper()))
        except ValueError:
            raise HTTPException(404, "That vehicle has no complaints here.") from None
        rows = _of_vehicle(w, w.matches(query), index, first_year, last_year)
        items = []
        for row in rows[offset : offset + limit]:
            text = w.text(int(row))
            number = int(w.cells["odino"][row])
            items.append(
                {
                    "odino": str(number),
                    "model_year": w.panel.first_year + int(w.cells["year"][row]),
                    "month": w.panel.month_label(int(w.cells["month"][row])),
                    "components": w.labels(int(row)),
                    "segments": mark(text, query) if text is not None else None,
                    "source_url": NHTSA.format(number),
                }
            )
        return {"total": int(rows.size), "items": items}

    return api


def official_router(folder: Path) -> APIRouter:
    api = APIRouter(prefix="/vehicles")

    @lru_cache(maxsize=1)
    def store() -> Store:
        return Store(folder / "official.sqlite")

    @api.get("/official")
    def official(
        make: Annotated[str, Query(max_length=60)],
        family: Annotated[str, Query(max_length=60)],
        first_year: Annotated[int, Query(ge=1950, le=2100)],
        last_year: Annotated[int, Query(ge=1950, le=2100)],
    ) -> dict[str, Any]:
        """NHTSA's recalls and investigations for a vehicle, for a person to compare."""
        rows = store().rows(
            """SELECT number, type, day, affected, text, led_to, model_years
            FROM covers JOIN action USING (number) WHERE make = ? AND family = ?
              AND EXISTS (SELECT 1 FROM json_each(model_years) WHERE value BETWEEN ? AND ?)
            ORDER BY day, number""",
            make.upper(), family.upper(), first_year, last_year,
        )  # fmt: skip
        for row in rows:
            row["text"] = zlib.decompress(row["text"]).decode()
            row["model_years"] = json.loads(row["model_years"])
            row["led_to"] = json.loads(row["led_to"]) if row["led_to"] else []
        return {"make": make.upper(), "family": family.upper(), "items": rows}

    return api


def _of_vehicle(w: Window, rows: Ints, family: int, first: int, last: int) -> Ints:
    year = w.cells["year"][rows] + w.panel.first_year
    kept = rows[(w.cells["family"][rows] == family) & (year >= first) & (year <= last)]
    ordered: Ints = kept[np.lexsort((w.cells["odino"][kept], w.cells["month"][kept]))]
    return ordered


def _leads(evidence: Evidence, minimum: int) -> list[int]:
    """One cohort per model: flagged ones by date, then the strongest of the rest."""
    never = evidence.log10_e.shape[1]
    ranked = sorted(
        (
            (never if (m := first_true(evidence.corrected[i])) is None else m,
             -float(evidence.log10_e[i, -1]), c.last_year - c.first_year, i)
            for i, c in enumerate(evidence.cohorts)
            if evidence.reports[i, -1] >= minimum and evidence.registered[i, -1]
        ),
    )  # fmt: skip
    best: dict[tuple[str, str], int] = {}
    for *_, i in ranked:
        best.setdefault((evidence.cohorts[i].make, evidence.cohorts[i].family), i)
    return sorted(
        best.values(),
        key=lambda i: (not evidence.corrected[i].any(), -float(evidence.log10_e[i, -1]), i),
    )


def _vehicle(
    w: Window,
    evidence: Evidence,
    i: int,
    rows: Ints,
    average: Floats,
    families: dict[tuple[str, str], int],
) -> dict[str, Any]:
    cohort = evidence.cohorts[i]
    index = families[(cohort.make, cohort.family)]
    years = slice(cohort.first_year - w.panel.first_year, cohort.last_year - w.panel.first_year + 1)
    mine = _of_vehicle(w, rows, index, cohort.first_year, cohort.last_year)
    spread = Counter(x for row in mine for x in w.labels(int(row)))
    corrected, alone = first_true(evidence.corrected[i]), first_true(evidence.alone[i])
    reports = evidence.reports[i]
    changed = np.nonzero(np.diff(reports, prepend=0))[0]
    return {
        "make": cohort.make,
        "family": cohort.family,
        "first_year": cohort.first_year,
        "last_year": cohort.last_year,
        "state": "FLAGGED" if corrected is not None else "WATCH" if alone is not None else "BELOW",
        "corrected_month": None if corrected is None else w.panel.month_label(corrected),
        "alone_month": None if alone is None else w.panel.month_label(alone),
        "reports": int(reports[-1]),
        "expected": round(float(average[index, years].sum()), 2),
        "complaints": int(evidence.complaints[i, -1]),
        "log10_e": float(evidence.log10_e[i, -1]),
        "components": [{"label": x, "complaints": n} for x, n in spread.most_common(8)],
        "timeline": [
            {
                "month": w.panel.month_label(int(m)),
                "reports": int(reports[m]),
                "log10_e": round(float(evidence.log10_e[i, m]), 3),
            }
            for m in changed
        ],
    }
