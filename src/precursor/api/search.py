"""From plain words to a mechanism: suggest a definition, then show what is stored for it.

Everything here is word matching over stored objects. No model is called.
"""

from __future__ import annotations

import re
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from precursor.api.params import ANY_MONTH
from precursor.api.store import Store

AXES = ("FUNCTION", "MODE", "CONDITION")
SUGGESTIONS = 3
VEHICLES = 25
MAX_WORDS = 12
# Words that say nothing about the failure.
COMMON = frozenset(
    "a an and are as at be been but by car cars did do does driving for from had has have he her"
    " his i in into is it its me my no not of off on or our out over she so than that the their"
    " them then there they this to truck up vehicle vehicles was we were what when where which"
    " while who will with you your".split()
)


class Words(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]


class Search(BaseModel):
    """A stored mechanism, or words that every matching complaint must contain."""

    model_config = ConfigDict(extra="forbid")
    mechanism_id: str | None = None
    words: Annotated[
        list[Annotated[str, StringConstraints(pattern=r"^\w{2,40}$")]], Field(max_length=MAX_WORDS)
    ] = []
    as_of: Annotated[str, StringConstraints(pattern=r"^(19|20)\d{2}-(0[1-9]|1[0-2])$")] | None = (
        None
    )


def useful_words(text: str) -> list[str]:
    found = dict.fromkeys(w.lower() for w in re.findall(r"\w{2,40}", text))
    return [w for w in found if w not in COMMON][:MAX_WORDS]


def router(store: Store) -> APIRouter:
    api = APIRouter()

    def nearest(kind: str, words: list[str]) -> list[dict[str, Any]]:
        if not words:
            return []
        return store.rows(
            "SELECT id FROM definition_text WHERE kind = ? AND definition_text MATCH ?"
            " ORDER BY rank LIMIT ?",
            kind, " OR ".join(f'"{w}"' for w in words), SUGGESTIONS,
        )  # fmt: skip

    @api.post("/mechanisms:draft")
    def draft(request: Words) -> dict[str, Any]:
        """Suggested categories and any mechanism already studied. A person confirms them."""
        words = useful_words(request.text)
        axes = {
            axis: [
                store.one("SELECT * FROM taxonomy WHERE axis = ? AND node = ?", axis, r["id"])
                for r in nearest(axis, words)
            ]
            for axis in AXES
        }
        studied = [
            store.one(
                "SELECT id, title, definition, includes, excludes, kind FROM mechanism"
                " WHERE id = ?", r["id"],
            )
            for r in nearest("MECHANISM", words)
        ]  # fmt: skip
        return {
            "text": request.text,
            "words": words,
            "suggested": axes,
            "studied": studied,
            "method": "WORD_MATCH",
            "status": "DRAFT",
        }

    @api.post("/mechanisms:search")
    def search(request: Search) -> dict[str, Any]:
        """Vehicles for a studied mechanism, or plain word counts when there is none."""
        until = request.as_of or ANY_MONTH
        if request.mechanism_id:
            mechanism = store.one("SELECT * FROM mechanism WHERE id = ?", request.mechanism_id)
            if mechanism is None:
                raise HTTPException(404, "There is no mechanism with that id.")
            vehicles = store.rows(
                """SELECT s.id AS signal_id, s.make, s.family, count(*) AS complaints,
                  min(c.visible_from) AS first, max(c.visible_from) AS last
                FROM decision d JOIN complaint c ON c.key = d.complaint_key
                JOIN signal s ON s.id = d.signal_id
                WHERE d.mechanism_id = ? AND d.outcome = 'COUNTED'
                  AND substr(c.visible_from, 1, 7) <= ?
                GROUP BY s.id ORDER BY s.position LIMIT ?""",
                request.mechanism_id, until, VEHICLES,
            )  # fmt: skip
            basis, searched = "TWO_AI_READERS", mechanism["funnel"]["read"]
        elif request.words:
            vehicles = store.rows(
                """SELECT c.make, c.family, count(*) AS complaints,
                  min(c.visible_from) AS first, max(c.visible_from) AS last
                FROM complaint_text t JOIN complaint c ON c.id = t.rowid
                WHERE complaint_text MATCH ? AND substr(c.visible_from, 1, 7) <= ?
                GROUP BY c.make, c.family ORDER BY 3 DESC, 1, 2 LIMIT ?""",
                " ".join(f'"{w}"' for w in request.words), until, VEHICLES,
            )  # fmt: skip
            basis = "WORDS_ONLY"
            searched = store.count("SELECT count(*) AS n FROM complaint")
        else:
            raise HTTPException(422, "Give a mechanism or some words.")
        return {
            "status": "FOUND" if vehicles else "NO_EVIDENCE",
            "basis": basis,
            "complaints_searched": searched,
            "vehicles": vehicles,
        }

    return api
