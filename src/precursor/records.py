"""Recalls, investigations and makers' notices for one vehicle, ranked by the searched words.

This only orders documents for a person to read. A shared word doesn't mean the same fault.
The hosted site imports this module, so it must not need the pipeline's libraries.
"""

from __future__ import annotations

import json
import lzma
import math
import re
import sqlite3
import zlib
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from typing import Any

from precursor.api.store import Store
from precursor.words import as_query

BLOCK = 256  # notices per compressed block in bulletins.sqlite
# A group of words found in more complaints than this says little about which document is relevant.
COMMON = 0.1
RECALL = "https://www.nhtsa.gov/recalls?nhtsaId={}"
NOTICE = "https://static.nhtsa.gov/odi/tsbs/{}/MC-{}-0001.pdf"


class Records:
    def __init__(self, folder: Path) -> None:
        self.official = Store(folder / "official.sqlite")
        self.bulletins = Store(folder / "bulletins.sqlite")

    @lru_cache(maxsize=16)  # noqa: B019 - lives as long as the server
    def _block(self, number: int) -> list[list[Any]]:
        body = self.bulletins.rows("SELECT body FROM block WHERE number = ?", number)[0]["body"]
        entries: list[list[Any]] = json.loads(lzma.decompress(body))
        return entries

    def of_vehicle(self, make: str, family: str, first: int, last: int) -> list[dict[str, Any]]:
        return self._actions(make, family, first, last) + self._notices(make, family, first, last)

    def _actions(self, make: str, family: str, first: int, last: int) -> list[dict[str, Any]]:
        rows = self.official.rows(
            """SELECT number, type, day, affected, title, text, led_to, model_years
            FROM covers JOIN action USING (number) WHERE make = ? AND family = ?
              AND EXISTS (SELECT 1 FROM json_each(model_years) WHERE value BETWEEN ? AND ?)
            ORDER BY day, number""",
            make, family, first, last,
        )  # fmt: skip
        return [
            {
                "source": r["type"],
                "number": r["number"],
                "campaign": r["number"],
                "day": r["day"],
                "last_day": r["day"],
                "copies": 1,
                "kind": None,
                "title": r["title"],
                "text": zlib.decompress(r["text"]).decode(),
                "affected": r["affected"],
                "model_years": json.loads(r["model_years"]),
                "led_to": json.loads(r["led_to"]) if r["led_to"] else [],
                "url": RECALL.format(r["number"]) if r["type"] == "RECALL" else None,
            }
            for r in rows
        ]

    def _notices(self, make: str, family: str, first: int, last: int) -> list[dict[str, Any]]:
        found = self.bulletins.one(
            "SELECT notices FROM vehicle WHERE make = ? AND family = ?", make, family
        )
        listed = json.loads(lzma.decompress(found["notices"])) if found else []
        items = []
        for place, years in listed:
            if not any(first <= y <= last for y in years):
                continue
            number, day, document, campaign, kind, text = self._block(place // BLOCK)[place % BLOCK]
            items.append(
                {
                    "source": "NOTICE",
                    "number": document or str(number),
                    "campaign": _campaign(document, campaign) or str(number),
                    "day": day,
                    "last_day": day,
                    "copies": 1,
                    "kind": kind,
                    "title": _title(text),
                    "text": text,
                    "affected": None,
                    "model_years": years,
                    "led_to": [],
                    "url": NOTICE.format(day[:4], number),
                }
            )
        return items


def _campaign(document: str, campaign: str) -> str:
    """Makers send one campaign as several documents: WTY031_DP, TSB_BOD055_R1 and so on."""
    parts = re.split(r"[_\s]+", document.strip())
    named = campaign or next((p for p in parts if re.search(r"\d", p)), document)
    return re.sub(r"(?<=\d)[-\s]?R(EV)?[-\s]?\d+$", "", named)  # a revision is the same campaign


def _title(text: str) -> str:
    head = re.split(r"\s+-\s+|\.\s", text, maxsplit=1)[0].strip(" -.")
    return head if len(head) <= 160 else head[:157].rsplit(" ", 1)[0] + "..."


def rank(
    items: list[dict[str, Any]], groups: list[list[str]], share: list[float]
) -> list[dict[str, Any]]:
    """Most telling words first. `share` is how much of all complaints each group appears in."""
    with closing(sqlite3.connect(":memory:")) as con:
        con.execute("CREATE VIRTUAL TABLE t USING fts5(text, tokenize='porter unicode61')")
        con.executemany(
            "INSERT INTO t(rowid, text) VALUES (?, ?)",
            enumerate(f"{i['title']} {i['text']}" for i in items),
        )
        hits = [
            {r for (r,) in con.execute("SELECT rowid FROM t WHERE t MATCH ?", [as_query([g])])}
            for g in groups
        ]
    telling = [s <= COMMON for s in share]
    if not any(telling):
        telling = [True] * len(groups)
    for n, item in enumerate(items):
        found = [i for i, h in enumerate(hits) if n in h]
        item["matched_groups"] = found
        item["relevant"] = any(telling[i] for i in found)
        item["score"] = round(sum(-math.log(max(share[i], 1e-6)) for i in found if telling[i]), 3)
    return sorted(items, key=lambda i: (-i["score"], i["day"], i["number"]))


def fold(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One entry per campaign, keeping the best match and the first and last dates."""
    kept: dict[str, dict[str, Any]] = {}
    for item in items:
        key = f"{item['source']} {item['campaign']}"
        if key not in kept:
            kept[key] = item
            continue
        best = kept[key]
        best["day"] = min(best["day"], item["day"])
        best["last_day"] = max(best["last_day"], item["day"])
        best["copies"] += 1
    return list(kept.values())
