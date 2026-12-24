"""Complaints and recall texts, with every quote marked in place."""

from __future__ import annotations

import re
from itertools import pairwise
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query

from precursor.api.params import ANY_MONTH, AsOf, Limit, Offset, Outcome
from precursor.api.store import Store

USED_BY = {
    "RECALL": "SELECT DISTINCT signal_id FROM event WHERE number = ? ORDER BY 1",
    "FILING": "SELECT DISTINCT signal_id FROM link WHERE document ->> 'number' = ? ORDER BY 1",
    "COMPLAINT": """SELECT DISTINCT signal_id FROM decision WHERE complaint_key = ?
      AND outcome = 'COUNTED' AND signal_id IS NOT NULL ORDER BY 1""",
}
NHTSA = "https://api.nhtsa.gov/complaints/odinumber?odinumber={}"


def segments(text: str, spans: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pieces that join back into the exact text, each listing the marks that cover it.

    The interface can then highlight quotes without working with offsets.
    """
    edges = sorted({0, len(text), *(s["start"] for s in spans), *(s["stop"] for s in spans)})
    pieces = []
    for start, stop in pairwise(edges):
        covering = [i for i, s in enumerate(spans) if s["start"] <= start and s["stop"] >= stop]
        pieces.append({"text": text[start:stop], "marks": covering})
    return pieces


def with_evidence(store: Store, complaint: dict[str, Any]) -> dict[str, Any]:
    spans = store.rows(
        "SELECT mechanism_id, kind, value, start, stop, quote, model, artifact_id FROM span"
        " WHERE complaint_key = ? ORDER BY start, stop", complaint["key"],
    )  # fmt: skip
    text = complaint.pop("text")
    return complaint | {
        "segments": segments(text, spans),
        "marks": [{k: v for k, v in s.items() if k not in ("start", "stop")} for s in spans],
        "readings": store.rows(
            "SELECT mechanism_id, position, model, raw_verdict, verdict, denied, rejected,"
            " artifact_id FROM reading WHERE complaint_key = ? ORDER BY mechanism_id, position",
            complaint["key"],
        ),
        "decisions": store.rows(
            "SELECT mechanism_id, outcome, basis, signal_id FROM decision WHERE complaint_key = ?",
            complaint["key"],
        ),
        "names": _named(store, "source", "target", complaint["key"]),
        "named_by": _named(store, "target", "source", complaint["key"]),
        "source_url": NHTSA.format(complaint["odino"]),
    }


def _named(store: Store, this: str, other: str, key: str) -> list[dict[str, Any]]:
    """Complaints linked by number. `read` says whether the AI read the other one."""
    rows = store.rows(
        f"""SELECT {other} AS key, {other}_day AS visible_from, c.key IS NOT NULL AS read
        FROM citation LEFT JOIN complaint c ON c.key = {other} WHERE {this} = ? ORDER BY 2, 1""",
        key,
    )
    return [
        r | {"read": bool(r["read"]), "source_url": NHTSA.format(r["key"].split("|")[0])}
        for r in rows
    ]


def router(store: Store) -> APIRouter:
    api = APIRouter()

    def find_complaint(key: str) -> dict[str, Any]:
        found = store.one("SELECT * FROM complaint WHERE key = ?", key)
        if found is None:
            raise HTTPException(404, "That complaint is not among those the AI read.")
        return found

    @api.get("/complaints/{key}")
    def complaint(key: str) -> dict[str, Any]:
        return with_evidence(store, find_complaint(key))

    def find_document(key: str) -> tuple[str, dict[str, Any]]:
        for kind, table in (("RECALL", "document"), ("FILING", "filing")):
            if found := store.one(f"SELECT * FROM {table} WHERE number = ?", key):
                return kind, found
        return "COMPLAINT", find_complaint(key)

    @api.get("/documents/{key}")
    def document(key: str, as_of: AsOf = None) -> dict[str, Any]:
        """When a document became public, its versions, and which signals use it."""
        kind, found = find_document(key)
        if (found["visible_from"] or ANY_MONTH)[:7] > (as_of or ANY_MONTH):
            raise HTTPException(404, "That document was not public yet, as far as we know.")
        uses = store.rows(USED_BY[kind], key)
        return {
            "id": key,
            "type": kind,
            "visible_from": found["visible_from"],
            "versions": [{"id": found["text_sha256"], "visible_from": found["visible_from"]}],
            "used_by": [r["signal_id"] for r in uses],
        }

    @api.get("/documents/{key}/versions/{version}")
    def document_version(key: str, version: str) -> dict[str, Any]:
        kind, found = find_document(key)
        if found["text_sha256"] != version:
            raise HTTPException(404, "That document has no such version.")
        return with_evidence(store, found) if kind == "COMPLAINT" else found

    @api.get("/explore")
    def explore(
        text: Annotated[str, Query(min_length=2, max_length=200)],
        mechanism: str | None = None,
        make: str | None = None,
        family: str | None = None,
        outcome: Outcome | None = None,
        as_of: AsOf = None,
        limit: Limit = 20,
        offset: Offset = 0,
    ) -> dict[str, Any]:
        """Search the words of every complaint the AI read."""
        words = re.findall(r"\w+", text)
        if not words:
            return {"total": 0, "items": []}
        filters = [
            ("d.mechanism_id = ?", mechanism),
            ("c.make = ?", make.upper() if make else None),
            ("c.family = ?", family.upper() if family else None),
            ("d.outcome = ?", outcome),
            ("substr(c.visible_from, 1, 7) <= ?", as_of),
        ]
        clause = "".join(f" AND {sql}" for sql, value in filters if value is not None)
        args = [" ".join(f'"{w}"' for w in words), *(v for _, v in filters if v is not None)]
        source = f"""FROM complaint_text t JOIN complaint c ON c.id = t.rowid
          JOIN decision d ON d.complaint_key = c.key WHERE complaint_text MATCH ?{clause}"""
        items = store.rows(
            f"SELECT DISTINCT c.* {source} ORDER BY rank, c.key LIMIT ? OFFSET ?",
            *args, limit, offset,
        )  # fmt: skip
        return {
            "total": store.count(f"SELECT count(DISTINCT c.key) AS n {source}", *args),
            "items": [with_evidence(store, r) for r in items],
        }

    return api
