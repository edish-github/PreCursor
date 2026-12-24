"""Test any words on every complaint in a window, with the same statistics as the AI results.

No model is involved. A match means the words appear, not that the failure was confirmed.
"""

from __future__ import annotations

import base64
import json
import lzma
import re
import sqlite3
import zlib
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any

import numpy as np
from fastapi import APIRouter, HTTPException, Query

from precursor.api.evidence import NHTSA, segments
from precursor.api.params import AsOf, Limit, Offset
from precursor.api.store import Store
from precursor.config import Statistics
from precursor.records import Records, fold, rank
from precursor.stats.panel import evaluate, expected
from precursor.words import (
    MAX_GROUPS,
    OPINIONS,
    WORD,
    Window,
    alike,
    as_query,
    describe,
    leads,
    named_vehicle,
    of_vehicle,
    spans,
    suggest,
)

MAX_WORDS = 10
MAX_ALIKE = 1500
RECORDS = 40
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

Make = Annotated[str, Query(max_length=60)]
Family = Annotated[str, Query(max_length=60)]
Year = Annotated[int, Query(ge=1950, le=2100)]


def _parse(groups: list[str]) -> list[list[str]]:
    parsed = [g.split(",") for g in groups]
    if any(len(g) > MAX_WORDS or not all(WORD.fullmatch(w) for w in g) for g in parsed):
        raise HTTPException(422, f"Use up to {MAX_WORDS} plain words, separated by commas.")
    return parsed


def _month_index(w: Window, as_of: str | None) -> int:
    last = w.panel.shape[2] - 1
    if as_of is None:
        return last
    year, month = map(int, as_of.split("-"))
    return max(0, min(last, year * 12 + month - 1 - w.panel.first_month))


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

    @lru_cache(maxsize=1)
    def second_reader() -> dict[str, Any]:
        path = folder / OPINIONS
        if not path.exists():
            return {"model": None, "read": {}}
        found: dict[str, Any] = json.loads(lzma.decompress(path.read_bytes()))
        return found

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
    def words(text: Annotated[str, Query(min_length=1, max_length=300)]) -> dict[str, Any]:
        """Turn a sentence into word groups the visitor can check and change."""
        listed = json.loads((folder / "word_groups.json").read_text())
        rest, named = named_vehicle(listed, chosen("now").by_complaints, text)
        return suggest(listed, rest) | {"named": named}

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
            "rise": [],
        }
        if not rows.size:
            return found
        reports = w.counts(rows)
        evidence = evaluate(w.panel, reports, settings)
        shown = leads(evidence, settings.min_incidents)
        average = expected(w.panel, reports)
        flagged = sum(bool(evidence.corrected[i].any()) for i in shown)
        return found | {
            "tested": int(evidence.registered[:, -1].sum()),
            "flagged": flagged,
            "vehicles": [
                describe(w, evidence, i, rows, average)
                | {"place": int(w.place[w.families.index((c.make, c.family))])}
                for i in shown[: max(VEHICLES, flagged)]  # flagged ones come first
                for c in [evidence.cohorts[i]]
            ],
            "rise": w.rise(reports),
        }

    @api.get("/ground")
    def ground(window: str = "now") -> dict[str, Any]:
        """Every complaint as a count by vehicle and month: the landscape before a search."""
        w = chosen(window)
        monthly = w.panel.counts.sum(axis=1)[w.order]
        return {
            "window": window,
            "first_month": w.panel.month_label(0),
            "months": w.panel.shape[2],
            "complaints": w.about["complaints"],
            "vehicles": [list(w.families[i]) for i in w.order],
            # Little-endian 16-bit counts, vehicle by vehicle, compressed.
            "counts": base64.b64encode(zlib.compress(monthly.astype("<u2").tobytes(), 9)).decode(),
        }

    @api.get("/ground/{mechanism_id}")
    def confirmed(mechanism_id: str) -> dict[str, Any]:
        """The same landscape raised by complaints the AI confirmed, for looking back in time."""
        w = chosen("past")
        place = {f: int(w.place[i]) for i, f in enumerate(w.families)}
        counted = store.rows(
            """SELECT c.make, c.family, substr(c.visible_from, 1, 7) AS month, count(*) AS reports
            FROM decision d JOIN complaint c ON c.key = d.complaint_key
            WHERE d.mechanism_id = ? AND d.outcome = 'COUNTED' GROUP BY 1, 2, 3""", mechanism_id,
        )  # fmt: skip
        if not counted:
            raise HTTPException(404, "There is no such mechanism.")
        flagged = store.rows(
            """SELECT id, make, family, first_year, last_year, corrected_month, recalled_later,
              recalled_on FROM signal WHERE mechanism_id = ? AND state = 'FLAGGED'
            ORDER BY position""", mechanism_id,
        )  # fmt: skip
        last = w.panel.shape[2] - 1
        return {
            "window": "past",
            "months": [w.panel.month_label(m) for m in range(last + 1)],
            "rise": [
                (place[r["make"], r["family"]], _month_index(w, r["month"]), r["reports"])
                for r in counted
                if (r["make"], r["family"]) in place
            ],
            "vehicles": [
                v | {"place": place[v["make"], v["family"]]}
                for v in flagged
                if (v["make"], v["family"]) in place
            ],
        }

    def vehicle(w: Window, make: str, family: str) -> int:
        try:
            return w.families.index((make.upper(), family.upper()))
        except ValueError:
            raise HTTPException(404, "That vehicle has no complaints here.") from None

    @api.get("/case")
    def case(
        group: Groups,
        make: Make,
        family: Family,
        first_year: Year,
        last_year: Year,
        without: Annotated[
            str,
            Query(
                pattern=r"^[\d,]*$",
                max_length=10_000,
                description="Complaints a person has taken out, separated by commas",
            ),
        ] = "",
        as_of: AsOf = None,
        window: str = "now",
    ) -> dict[str, Any]:
        """One vehicle month by month, counted again without the complaints a person removed.

        Reports can only be taken out, and only from this vehicle, so a person's judgement can
        weaken the evidence but never strengthen it.
        """
        settings = Statistics.model_validate(store.meta("settings"))
        w = chosen(window)
        index = vehicle(w, make, family)
        rows = w.matches(as_query(_parse(group)))
        out = [int(n) for n in without.split(",") if n]
        dropped = rows[np.isin(w.cells["odino"][rows], out) & (w.cells["family"][rows] == index)]
        rows = np.setdiff1d(rows, dropped)
        if as_of is not None and as_of < w.panel.month_label(0):
            raise HTTPException(422, f"These complaints start in {w.panel.month_label(0)}.")
        last = _month_index(w, as_of)
        rows = rows[w.cells["month"][rows] <= last]
        panel = w.until(last)
        reports = w.counts(rows)[:, :, : last + 1]
        evidence = evaluate(panel, reports, settings)
        choices = spans(w, evidence, *w.families[index])
        about = {
            "window": window,
            "as_of": as_of,
            "removed": int(of_vehicle(w, dropped, index, first_year, last_year).size),
            "months": [w.panel.month_label(m) for m in range(last + 1)],
            "choices": [c for _, c in choices],
            "tested": int(evidence.registered[:, -1].sum()),
            "settings": {
                "null_odds_ratio": settings.null_odds_ratio,
                "alpha": settings.alpha,
                "fdr_q": settings.fdr_q,
                "min_incidents": settings.min_incidents,
            },
        }
        place = next(
            (i for i, c in choices if (c["first_year"], c["last_year"]) == (first_year, last_year)),
            None,
        )
        if place is None:
            return about | {"status": "TOO_FEW_COMPLAINTS"}
        years = slice(first_year - panel.first_year, last_year - panel.first_year + 1)
        average = expected(panel, reports)
        usual = average[index, years].sum(axis=0).cumsum()
        return (
            about
            | describe(w, evidence, place, rows, average)
            | {
                "status": "TESTED",
                "line": [int(n) for n in evidence.reports[place]],
                "usual": [round(float(n), 2) for n in usual],
            }
        )

    @api.get("/alike")
    def same_event(
        group: Groups,
        make: Make,
        family: Family,
        first_year: Year,
        last_year: Year,
        window: str = "now",
    ) -> dict[str, Any]:
        """Reports that may describe one event twice, for a person to compare. Nothing is merged."""
        w = chosen(window)
        index = vehicle(w, make, family)
        rows = of_vehicle(w, w.matches(as_query(_parse(group))), index, first_year, last_year)
        texts = {
            int(w.cells["odino"][row]): text
            for row in rows[:MAX_ALIKE]
            if (text := w.text(int(row))) is not None
        }
        return {"compared": len(texts), "total": int(rows.size), "pairs": alike(texts)}

    @lru_cache(maxsize=1)
    def records() -> Records:
        return Records(folder)

    @api.get("/records")
    def vehicle_records(
        group: Groups,
        make: Make,
        family: Family,
        first_year: Year,
        last_year: Year,
        window: str = "now",
    ) -> dict[str, Any]:
        """Recalls, investigations and makers' notices, the ones using these words first."""
        w = chosen(window)
        groups = _parse(group)
        share = [w.matches(as_query([g])).size / w.about["complaints"] for g in groups]
        found = records().of_vehicle(make.upper(), family.upper(), first_year, last_year)
        listed = fold(rank(found, groups, share))
        # A recall that shares only everyday words must still be named, or "none" would be untrue.
        shown = [
            i for n, i in enumerate(listed)
            if n < RECORDS or i["relevant"] or (i["source"] == "RECALL" and i["matched_groups"])
        ]  # fmt: skip
        either = as_query([[word for g in groups for word in g]])
        return {
            "basis": "WORDS_ONLY",
            "total": len(listed),
            "relevant": sum(i["relevant"] for i in listed),
            "items": [
                {k: v for k, v in i.items() if k != "text"} | {"segments": mark(i["text"], either)}
                for i in shown
            ],
        }

    @api.get("/opinions")
    def opinions(
        group: Groups,
        make: Make,
        family: Family,
        first_year: Year,
        last_year: Year,
        window: str = "now",
    ) -> dict[str, Any]:
        """What an AI made of these reports, if it has read most of them. It changes no count."""
        w = chosen(window)
        rows = of_vehicle(
            w, w.matches(as_query(_parse(group))), vehicle(w, make, family), first_year, last_year
        )
        numbers = [str(n) for n in w.cells["odino"][rows]]
        stored = second_reader()
        asked = max(
            stored["read"], key=lambda q: sum(n in stored["read"][q] for n in numbers), default=None
        )
        answers = stored["read"].get(asked, {})
        items = {n: answers[n] for n in numbers if n in answers}
        if 2 * len(items) < len(numbers) or not items:
            return {"question": None, "model": None, "items": {}}
        return {"question": asked, "model": stored["model"], "items": items}

    @api.get("/reader")
    def reader() -> dict[str, Any]:
        """How the AI's reading went, with one report shown as it was sent and as it was quoted."""
        stored = second_reader()
        example = stored.get("example")
        if example:
            text, quote = example["text"], example["quote"]
            start = text.find(quote)
            spans = [{"start": start, "stop": start + len(quote)}] if start >= 0 else []
            example = {
                "odino": example["odino"],
                "sent": example["sent"],
                "segments": segments(text, spans),
            }
        return {
            "model": stored["model"],
            "reports": len({n for answers in stored["read"].values() for n in answers}),
            "quotes": stored.get("quotes", 0),
            "rejected": stored.get("rejected", 0),
            "example": example,
        }

    @api.get("/complaints")
    def matching_complaints(
        group: Groups,
        make: Make,
        family: Family,
        first_year: Year,
        last_year: Year,
        window: str = "now",
        limit: Limit = 5,
        offset: Offset = 0,
    ) -> dict[str, Any]:
        """The complaints behind one vehicle's count, oldest first, with the words marked."""
        w = chosen(window)
        query = as_query(_parse(group))
        index = vehicle(w, make, family)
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
        make: Make,
        family: Family,
        first_year: Year,
        last_year: Year,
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
