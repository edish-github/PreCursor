"""An analyst's decision on a dossier. Kept forever and never edited; a new one replaces it."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from precursor.api.signals import dossier_lines, find_signal
from precursor.api.store import Store

Reason = Literal[
    "EVIDENCE_IS_CONVINCING",
    "SEVERE_OUTCOME",
    "NEEDS_MORE_REPORTS",
    "ALREADY_KNOWN",
    "QUOTES_DO_NOT_SUPPORT_IT",
    "ANOTHER_CAUSE_IS_LIKELY",
    "REPEATED_REPORTS",
    "OUT_OF_SCOPE",
]
SCHEMA = """CREATE TABLE IF NOT EXISTS decision(
  id TEXT PRIMARY KEY, signal_id TEXT NOT NULL, dossier_version TEXT NOT NULL,
  analyst TEXT NOT NULL, decision TEXT NOT NULL, reasons TEXT NOT NULL, note TEXT NOT NULL,
  decided_at TEXT NOT NULL, supersedes TEXT);
CREATE TRIGGER IF NOT EXISTS no_edits BEFORE UPDATE ON decision
  BEGIN SELECT RAISE(ABORT, 'decisions are never edited'); END;
CREATE TRIGGER IF NOT EXISTS no_deletes BEFORE DELETE ON decision
  BEGIN SELECT RAISE(ABORT, 'decisions are never deleted'); END;"""


class NewDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dossier_version: str
    analyst: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    decision: Literal["ESCALATE", "MONITOR", "DISMISS"]
    reasons: list[Reason] = Field(min_length=1, max_length=8)
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ""


def router(store: Store, path: Path | None) -> APIRouter:
    api = APIRouter(prefix="/signals/{signal_id}/decisions")

    def connect() -> sqlite3.Connection:
        if path is None:
            raise HTTPException(403, "This site does not store decisions. Yours stay with you.")
        path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(path)
        con.row_factory = sqlite3.Row
        con.executescript(SCHEMA)
        return con

    def history(con: sqlite3.Connection, signal_id: str) -> list[dict[str, Any]]:
        rows = con.execute(
            "SELECT * FROM decision WHERE signal_id = ? ORDER BY rowid DESC", [signal_id]
        )
        return [dict(r) | {"reasons": json.loads(r["reasons"])} for r in rows]

    @api.get("")
    def decisions(signal_id: str) -> dict[str, Any]:
        """Newest first."""
        find_signal(store, signal_id)
        con = connect()
        try:
            return {"items": history(con, signal_id)}
        finally:
            con.close()

    @api.post("", status_code=201)
    def decide(signal_id: str, new: NewDecision) -> dict[str, Any]:
        find_signal(store, signal_id)
        if new.dossier_version != dossier_lines(store, signal_id)[1]:
            raise HTTPException(409, "The dossier has changed since you opened it.")
        con = connect()
        try:
            with con:
                con.execute("BEGIN IMMEDIATE")
                earlier = history(con, signal_id)
                con.execute(
                    "INSERT INTO decision VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [
                        str(uuid.uuid4()), signal_id, new.dossier_version, new.analyst,
                        new.decision, json.dumps(new.reasons), new.note,
                        datetime.now(UTC).isoformat(timespec="seconds"),
                        earlier[0]["id"] if earlier else None,
                    ],
                )  # fmt: skip
            return history(con, signal_id)[0]
        finally:
            con.close()

    return api
