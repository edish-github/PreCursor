"""The queue, and everything about one signal. With as_of, nothing later is shown."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import APIRouter, HTTPException

from precursor.api.evidence import with_evidence
from precursor.api.params import ANY_MONTH, STATES, AsOf, Kind, Limit, Offset, State
from precursor.api.store import Store


def find_signal(store: Store, signal_id: str) -> dict[str, Any]:
    signal = store.one("SELECT * FROM signal WHERE id = ?", signal_id)
    if signal is None:
        raise HTTPException(404, "There is no signal with that id.")
    return signal


def dossier_lines(store: Store, signal_id: str) -> tuple[list[dict[str, Any]], str]:
    """The dossier's sentences and a version that changes when any of them do."""
    lines = store.rows(
        "SELECT section, position, text, refs FROM statement WHERE signal_id = ?"
        " ORDER BY section, position", signal_id,
    )  # fmt: skip
    return lines, hashlib.sha256(json.dumps(lines, sort_keys=True).encode()).hexdigest()


def router(store: Store) -> APIRouter:
    api = APIRouter(prefix="/signals")
    minimum = int(store.meta("settings")["min_incidents"])

    @api.get("")
    def signals(
        kind: Kind = "PRODUCT",
        mechanism: str | None = None,
        state: State | None = None,
        make: str | None = None,
        as_of: AsOf = None,
        limit: Limit = 50,
        offset: Offset = 0,
    ) -> dict[str, Any]:
        rows = store.rows(
            """SELECT s.*, m.title FROM signal s JOIN mechanism m ON m.id = s.mechanism_id
            WHERE m.kind = ? AND (?2 IS NULL OR m.id = ?2) AND (?3 IS NULL OR s.make = ?3)
            ORDER BY s.position""",
            kind, mechanism, make.upper() if make else None,
        )  # fmt: skip
        if as_of:
            rows = _at(store, rows, as_of, minimum)
        states = {name: sum(r["state"] == name for r in rows) for name in STATES}
        chosen = [r for r in rows if state is None or r["state"] == state]
        return {
            "as_of": as_of,
            "states": states,
            "total": len(chosen),
            "items": chosen[offset : offset + limit],
        }

    @api.get("/{signal_id}")
    def signal(signal_id: str) -> dict[str, Any]:
        found = find_signal(store, signal_id)
        return found | {
            "cohorts": store.rows("SELECT * FROM cohort WHERE signal_id = ?", signal_id),
            "events": store.rows("SELECT * FROM event WHERE signal_id = ? ORDER BY day", signal_id),
            "mechanism": store.one("SELECT * FROM mechanism WHERE id = ?", found["mechanism_id"]),
        }

    @api.get("/{signal_id}/timeline")
    def timeline(signal_id: str, as_of: AsOf = None) -> dict[str, Any]:
        """Evidence month by month."""
        found = find_signal(store, signal_id)
        until = as_of or ANY_MONTH
        return {
            "as_of": as_of,
            "cohort_id": found["cohort_id"],
            "looks": store.rows(
                "SELECT month, complaints, reports, log10_e, hypotheses, alone, corrected FROM look"
                " WHERE signal_id = ? AND month <= ? ORDER BY month", signal_id, until,
            ),
            "reports": store.rows(
                """SELECT c.key, c.odino, c.model, c.model_year, c.visible_from, c.crash, c.fire,
                  c.injured, c.deaths, s.quote FROM decision d
                JOIN complaint c ON c.key = d.complaint_key
                LEFT JOIN span s ON s.complaint_key = c.key AND s.mechanism_id = d.mechanism_id
                  AND s.kind = 'MECHANISM'
                WHERE d.signal_id = ? AND d.outcome = 'COUNTED'
                  AND substr(c.visible_from, 1, 7) <= ? ORDER BY c.visible_from, c.key""",
                signal_id, until,
            ),
            "events": store.rows(
                "SELECT * FROM event WHERE signal_id = ? AND substr(day, 1, 7) <= ? ORDER BY day",
                signal_id, until,
            ),
        }  # fmt: skip

    @api.get("/{signal_id}/dossier")
    def dossier(signal_id: str) -> dict[str, Any]:
        found = find_signal(store, signal_id)
        lines, version = dossier_lines(store, signal_id)
        return {
            "signal": found,
            "version": version,
            "label": "HYPOTHESIS",
            "hypothesis": found["hypothesis"],
            "sections": {
                name: [x for x in lines if x["section"] == name]
                for name in ("FOR", "AGAINST", "LIMITS")
            },
        }

    @api.get("/{signal_id}/chain")
    def chain(signal_id: str, as_of: AsOf = None) -> dict[str, Any]:
        """Links between failures, recounted for the chosen month."""
        find_signal(store, signal_id)
        until = as_of or ANY_MONTH
        links = store.rows("SELECT * FROM link WHERE signal_id = ?", signal_id)
        public = {
            r["key"]
            for r in store.rows(
                """SELECT DISTINCT c.key FROM link l, json_each(l.complaint_keys) j
                JOIN complaint c ON c.key = j.value
                WHERE l.signal_id = ? AND substr(c.visible_from, 1, 7) <= ?""", signal_id, until,
            )
        }  # fmt: skip
        shown = []
        for link in links:
            if document := link["document"]:
                if (document["visible_from"] or ANY_MONTH)[:7] <= until:
                    shown.append(link)
                continue
            keys = [k for k in link["complaint_keys"] if k in public]
            if keys:
                status = "ACTIVE" if len(keys) >= minimum else "REJECTED_UNSUPPORTED"
                shown.append(
                    link | {"complaint_keys": keys, "incidents": len(keys), "status": status}
                )
        return {
            "as_of": as_of,
            "minimum_complaints": minimum,
            "joined": store.rows(
                """SELECT c.key, c.model, c.model_year, c.visible_from, c.crash, c.injured, c.deaths
                FROM joined x JOIN complaint c ON c.key = x.complaint_key
                WHERE x.signal_id = ? AND substr(c.visible_from, 1, 7) <= ?
                ORDER BY c.visible_from, c.key""", signal_id, until,
            ),
            "links": [x for x in shown if x["status"] == "ACTIVE"],
            "rejected": [x for x in shown if x["status"] != "ACTIVE"],
        }  # fmt: skip

    @api.get("/{signal_id}/cohorts")
    def cohorts(signal_id: str) -> dict[str, Any]:
        """Reports against what the average rate of comparable vehicles would give."""
        find_signal(store, signal_id)
        rows = store.rows(
            "SELECT * FROM cohort WHERE signal_id = ? ORDER BY first_year, last_year", signal_id
        )
        return {
            "items": [
                r | {"ratio": round(r["reports"] / r["expected"], 2) if r["expected"] else None}
                for r in rows
            ]
        }

    @api.get("/{signal_id}/tests")
    def tests(signal_id: str) -> dict[str, Any]:
        found = find_signal(store, signal_id)
        mechanism = store.one(
            "SELECT calibration FROM mechanism WHERE id = ?", found["mechanism_id"]
        )
        return {
            "cohorts": store.rows("SELECT * FROM cohort WHERE signal_id = ?", signal_id),
            "settings": store.meta("settings"),
            "claim_scope": "EXPLORATORY",
            "calibration": mechanism["calibration"] if mechanism else None,
        }

    @api.get("/{signal_id}/component-view")
    def component_view(signal_id: str) -> dict[str, Any]:
        """How NHTSA's own codes and plain keywords did on the same vehicles."""
        found = find_signal(store, signal_id)
        return {
            "spread": store.rows(
                """SELECT j.value AS label, count(*) AS complaints FROM decision d
                JOIN complaint c ON c.key = d.complaint_key, json_each(c.components) j
                WHERE d.signal_id = ? AND d.outcome = 'COUNTED' GROUP BY 1 ORDER BY 2 DESC, 1""",
                signal_id,
            ),
            "baselines": store.rows("SELECT * FROM baseline WHERE signal_id = ?", signal_id),
            "all_vehicles": store.rows(
                "SELECT kind, label, cohorts, models, recalled FROM source_summary"
                " WHERE mechanism_id = ? ORDER BY models DESC", found["mechanism_id"],
            ),
        }  # fmt: skip

    @api.get("/{signal_id}/reports")
    def reports(
        signal_id: str, as_of: AsOf = None, limit: Limit = 50, offset: Offset = 0
    ) -> dict[str, Any]:
        """The counted complaints in full, with every mark and reading."""
        find_signal(store, signal_id)
        source = """FROM decision d JOIN complaint c ON c.key = d.complaint_key
          WHERE d.signal_id = ? AND d.outcome = 'COUNTED' AND substr(c.visible_from, 1, 7) <= ?"""
        until = as_of or ANY_MONTH
        rows = store.rows(
            f"SELECT c.* {source} ORDER BY c.visible_from, c.key LIMIT ? OFFSET ?",
            signal_id, until, limit, offset,
        )  # fmt: skip
        return {
            "total": store.count(f"SELECT count(*) AS n {source}", signal_id, until),
            "items": [with_evidence(store, r) for r in rows],
        }

    return api


def _at(store: Store, rows: list[dict[str, Any]], month: str, minimum: int) -> list[dict[str, Any]]:
    """The queue as it stood then. Whatever depends on later facts is blanked."""
    looks = {
        r["signal_id"]: r
        for r in store.rows(
            "SELECT signal_id, complaints, reports, log10_e FROM look WHERE month = ?", month
        )
    }
    then: list[dict[str, Any]] = []
    for row in rows:
        look = looks.get(row["id"])
        if look is None or look["reports"] == 0:
            continue
        flagged = row["state"] == "FLAGGED" and row["corrected_month"] <= month
        watched = row["alone_month"] is not None and row["alone_month"] <= month
        enough = look["reports"] >= minimum
        publicised = "PUBLICITY_DOMINATED" in row["codes"] and watched
        if publicised:
            state, codes = "ABSTAINED", ["PUBLICITY_DOMINATED"]
        else:
            state = "FLAGGED" if flagged else "WATCH" if watched and enough else "ABSTAINED"
            codes = [] if state != "ABSTAINED" else ["EVIDENCE_BELOW_THRESHOLD"]
        if not enough:
            codes.insert(0, "LOW_SUPPORT")
        recalled = row["recalled_on"] is not None and row["recalled_on"][:7] <= month
        then.append(
            row
            | {
                "state": state,
                "codes": codes,
                "complaints": look["complaints"],
                "reports": look["reports"],
                "log10_e": look["log10_e"],
                "peak_log10_e": None,
                "severity": None,
                "hypothesis": None,
                "publicity_share": None,
                "alone_month": row["alone_month"] if watched else None,
                "corrected_month": row["corrected_month"] if flagged else None,
                "reports_when_flagged": row["reports_when_flagged"] if flagged else None,
            }
            | ({} if recalled else dict.fromkeys(("recalled_later", "recalled_on", "months_ahead")))
        )
    then.sort(key=lambda r: (STATES.index(r["state"]), -r["log10_e"], r["id"]))
    return [r | {"position": i} for i, r in enumerate(then, 1)]
