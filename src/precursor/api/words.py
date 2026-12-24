"""Test any words on every complaint in a window, with the same statistics as the AI results.

No model is involved. A match means the words appear, not that the failure was confirmed.
"""

from __future__ import annotations

import json
import re
import sqlite3
import zlib
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query

from precursor.api.evidence import NHTSA, segments
from precursor.api.params import Limit, Offset
from precursor.api.store import Store
from precursor.config import Statistics
from precursor.stats.panel import evaluate
from precursor.words import (
    MAX_GROUPS,
    WORD,
    Window,
    as_query,
    describe,
    expected,
    leads,
    of_vehicle,
    suggest,
)

MAX_WORDS = 10
VEHICLES = 20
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


def _parse(groups: list[str]) -> list[list[str]]:
    parsed = [g.split(",") for g in groups]
    if any(len(g) > MAX_WORDS or not all(WORD.fullmatch(w) for w in g) for g in parsed):
        raise HTTPException(422, f"Use up to {MAX_WORDS} plain words, separated by commas.")
    return parsed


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
        rows = w.matches(as_query(_parse(group)))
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
        shown = leads(evidence, settings.min_incidents)
        average = expected(w.panel, reports)
        return found | {
            "tested": int(evidence.registered[:, -1].sum()),
            "flagged": sum(bool(evidence.corrected[i].any()) for i in shown),
            "vehicles": [describe(w, evidence, i, rows, average) for i in shown[:VEHICLES]],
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
        query = as_query(_parse(group))
        try:
            index = w.families.index((make.upper(), family.upper()))
        except ValueError:
            raise HTTPException(404, "That vehicle has no complaints here.") from None
        rows = of_vehicle(w, w.matches(query), index, first_year, last_year)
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


WATCH_NOTES = [
    "Counts are complaints that use the words, not confirmed reports.",
    "A flag means owners report this more often than for other vehicles. No defect has been"
    " established.",
    "No official record listed means none was found using these words. Read the vehicle's full"
    " official record before concluding anything.",
]


def watchlist_router(folder: Path) -> APIRouter:
    api = APIRouter(prefix="/watchlist")

    @lru_cache(maxsize=1)
    def stored() -> dict[str, Any]:
        try:
            found: dict[str, Any] = json.loads((folder / "watchlist.json").read_text())
        except FileNotFoundError:
            raise HTTPException(404, "The watchlist has not been built.") from None
        return found

    @api.get("")
    def watchlist(
        pattern: Annotated[str | None, Query(max_length=60)] = None,
        make: Annotated[str | None, Query(max_length=60)] = None,
        official: Annotated[bool | None, Query(description="Has a matching record")] = None,
        limit: Limit = 20,
        offset: Offset = 0,
    ) -> dict[str, Any]:
        """Vehicles that stand out today for a fixed list of failures."""
        items = [
            i for i in stored()["items"]
            if (pattern is None or i["pattern"] == pattern)
            and (make is None or i["make"] == make.upper())
            and (official is None or bool(i["official"]) == official)
        ]  # fmt: skip
        about = {k: v for k, v in stored().items() if k not in ("items", "look_ahead")}
        return about | {
            "basis": "WORDS_ONLY",
            "claim_scope": "EXPLORATORY",
            "notes": WATCH_NOTES,
            "total": len(items),
            "items": items[offset : offset + limit],
        }

    @api.get("/look-ahead")
    def look_ahead() -> dict[str, Any]:
        """Whether official action followed more often for flagged vehicles, and its limits."""
        found: dict[str, Any] | None = stored()["look_ahead"]
        if found is None:
            raise HTTPException(404, "The look-ahead check has not been run.")
        return found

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
            """SELECT number, type, day, affected, title, text, led_to, model_years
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
