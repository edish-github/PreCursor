"""The HTTP API. It serves stored results and never calls a model."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from precursor.api.evidence import segments
from precursor.api.store import Store

DEFAULT_RESULTS = Path(__file__).resolve().parents[3] / "data" / "release" / "results.sqlite"
CODES = {400: "VALIDATION", 404: "NOT_FOUND", 405: "NOT_ALLOWED", 422: "VALIDATION"}
MONTH = r"^\d{4}-(0[1-9]|1[0-2])$"
NHTSA = "https://api.nhtsa.gov/complaints/odinumber?odinumber={}"

State = Literal["FLAGGED", "WATCH", "ABSTAINED"]
AsOf = Annotated[
    str | None,
    Query(pattern=MONTH, description="Show only what was public by the end of this month"),
]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=100_000)]


def create_app(results: Path | None = None) -> FastAPI:
    store = Store(results or Path(os.environ.get("PRECURSOR_RESULTS", DEFAULT_RESULTS)))
    app = FastAPI(
        title="Precursor", version="1", docs_url="/api/docs", openapi_url="/api/openapi.json"
    )
    app.add_middleware(GZipMiddleware, minimum_size=1000)
    _errors(app)

    @app.middleware("http")
    async def headers(request: Request, call_next: Any) -> Response:
        response: Response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/api/v1") and response.status_code == 200:
            response.headers["Cache-Control"] = "public, max-age=300, stale-while-revalidate=86400"
        return response

    def signal_or_404(signal_id: str) -> dict[str, Any]:
        signal = store.one("SELECT * FROM signal WHERE id = ?", signal_id)
        if signal is None:
            raise HTTPException(404, "There is no signal with that id.")
        return signal

    @app.get("/api/v1/health")
    def health() -> dict[str, Any]:
        built = store.one("SELECT value FROM meta WHERE key = 'built_at'")
        return {"status": "ok", "results_built_at": (built or {}).get("value", "").strip('"')}

    @app.get("/api/v1/mechanisms")
    def mechanisms() -> dict[str, Any]:
        return {"items": store.rows("SELECT * FROM mechanism ORDER BY kind DESC, id")}

    @app.get("/api/v1/signals")
    def signals(
        mechanism: str | None = None,
        state: State | None = None,
        make: str | None = None,
        recalled: bool | None = None,
        limit: Limit = 50,
        offset: Offset = 0,
    ) -> dict[str, Any]:
        where, args = ["1 = 1"], []
        for column, value in (("mechanism_id", mechanism), ("state", state), ("make", make)):
            if value is not None:
                where.append(f"{column} = ?")
                args.append(value.upper() if column == "make" else value)
        if recalled is not None:
            where.append(f"recalled_later IS {'NOT ' if recalled else ''}NULL")
        clause = " AND ".join(where)
        total = store.one(f"SELECT count(*) AS n FROM signal WHERE {clause}", *args)
        items = store.rows(
            f"SELECT * FROM signal WHERE {clause} ORDER BY position LIMIT ? OFFSET ?",
            *args, limit, offset,
        )  # fmt: skip
        return {"total": total["n"] if total else 0, "items": items}

    @app.get("/api/v1/signals/{signal_id}")
    def signal(signal_id: str) -> dict[str, Any]:
        found = signal_or_404(signal_id)
        return found | {
            "cohorts": store.rows("SELECT * FROM cohort WHERE signal_id = ?", signal_id),
            "events": store.rows("SELECT * FROM event WHERE signal_id = ? ORDER BY day", signal_id),
            "mechanism": store.one(
                "SELECT * FROM mechanism WHERE id = ?", found["mechanism_id"]
            ),
        }  # fmt: skip

    @app.get("/api/v1/signals/{signal_id}/timeline")
    def timeline(signal_id: str, as_of: AsOf = None) -> dict[str, Any]:
        """Evidence month by month. With as_of, nothing after that month is included."""
        found = signal_or_404(signal_id)
        until = as_of or "9999-12"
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

    @app.get("/api/v1/signals/{signal_id}/dossier")
    def dossier(signal_id: str) -> dict[str, Any]:
        found = signal_or_404(signal_id)
        lines = store.rows(
            "SELECT section, position, text, refs FROM statement WHERE signal_id = ?"
            " ORDER BY section, position", signal_id,
        )  # fmt: skip
        return {
            "signal": found,
            "label": "HYPOTHESIS",
            "hypothesis": found["hypothesis"],
            "sections": {
                name: [x for x in lines if x["section"] == name]
                for name in ("FOR", "AGAINST", "LIMITS")
            },
        }

    @app.get("/api/v1/signals/{signal_id}/chain")
    def chain(signal_id: str) -> dict[str, Any]:
        signal_or_404(signal_id)
        links = store.rows("SELECT * FROM link WHERE signal_id = ?", signal_id)
        return {
            "links": [x for x in links if x["status"] == "ACTIVE"],
            "rejected": [x for x in links if x["status"] != "ACTIVE"],
        }

    @app.get("/api/v1/signals/{signal_id}/tests")
    def tests(signal_id: str) -> dict[str, Any]:
        found = signal_or_404(signal_id)
        settings = store.one("SELECT value FROM meta WHERE key = 'settings'")
        return {
            "cohorts": store.rows("SELECT * FROM cohort WHERE signal_id = ?", signal_id),
            "settings": _load(settings),
            "claim_scope": "EXPLORATORY",
            "calibration": (
                store.one("SELECT calibration FROM mechanism WHERE id = ?", found["mechanism_id"])
                or {}
            ).get("calibration"),
        }  # fmt: skip

    @app.get("/api/v1/signals/{signal_id}/component-view")
    def component_view(signal_id: str) -> dict[str, Any]:
        """How NHTSA's own codes and plain keywords did on the same vehicles."""
        found = signal_or_404(signal_id)
        spread = store.rows(
            """SELECT j.value AS label, count(*) AS complaints FROM decision d
            JOIN complaint c ON c.key = d.complaint_key, json_each(c.components) j
            WHERE d.signal_id = ? AND d.outcome = 'COUNTED' GROUP BY 1 ORDER BY 2 DESC, 1""",
            signal_id,
        )
        return {
            "spread": spread,
            "baselines": store.rows("SELECT * FROM baseline WHERE signal_id = ?", signal_id),
            "all_vehicles": store.rows(
                "SELECT kind, label, cohorts, models, recalled FROM source_summary"
                " WHERE mechanism_id = ? ORDER BY models DESC", found["mechanism_id"],
            ),
        }  # fmt: skip

    @app.get("/api/v1/signals/{signal_id}/reports")
    def reports(signal_id: str, limit: Limit = 50, offset: Offset = 0) -> dict[str, Any]:
        signal_or_404(signal_id)
        rows = store.rows(
            """SELECT c.* FROM decision d JOIN complaint c ON c.key = d.complaint_key
            WHERE d.signal_id = ? AND d.outcome = 'COUNTED'
            ORDER BY c.visible_from, c.key LIMIT ? OFFSET ?""",
            signal_id, limit, offset,
        )  # fmt: skip
        return {"items": [_with_evidence(store, r) for r in rows]}

    @app.get("/api/v1/complaints/{key}")
    def complaint(key: str) -> dict[str, Any]:
        found = store.one("SELECT * FROM complaint WHERE key = ?", key)
        if found is None:
            raise HTTPException(404, "That complaint is not among those the AI read.")
        return _with_evidence(store, found)

    @app.get("/api/v1/explore")
    def explore(
        text: Annotated[str, Query(min_length=2, max_length=200)],
        mechanism: str | None = None,
        make: str | None = None,
        outcome: Literal["COUNTED", "NOT_REPORTED", "UNCLEAR"] | None = None,
        as_of: AsOf = None,
        limit: Limit = 20,
        offset: Offset = 0,
    ) -> dict[str, Any]:
        """Search the words of every complaint the AI read."""
        words = re.findall(r"\w+", text)
        if not words:
            return {"total": 0, "items": []}
        match = " ".join(f'"{w}"' for w in words)
        filters = [
            ("d.mechanism_id = ?", mechanism),
            ("c.make = ?", make.upper() if make else None),
            ("d.outcome = ?", outcome),
            ("substr(c.visible_from, 1, 7) <= ?", as_of),
        ]
        clause = "".join(f" AND {sql}" for sql, value in filters if value is not None)
        args = [match, *(value for _, value in filters if value is not None)]
        source = f"""FROM complaint_text t JOIN complaint c ON c.id = t.rowid
          JOIN decision d ON d.complaint_key = c.key WHERE complaint_text MATCH ?{clause}"""
        total = store.one(f"SELECT count(DISTINCT c.key) AS n {source}", *args)
        items = store.rows(
            f"SELECT DISTINCT c.* {source} ORDER BY rank, c.key LIMIT ? OFFSET ?",
            *args, limit, offset,
        )  # fmt: skip
        return {
            "total": total["n"] if total else 0,
            "items": [_with_evidence(store, r) for r in items],
        }

    @app.get("/api/v1/trust")
    def trust(mechanism: str) -> dict[str, Any]:
        rows = store.rows("SELECT key, value FROM trust WHERE mechanism_id = ?", mechanism)
        if not rows:
            raise HTTPException(404, "There are no measurements for that mechanism.")
        return {r["key"]: _load(r) for r in rows}

    @app.get("/api/v1/about")
    def about() -> dict[str, Any]:
        """Where every number comes from: files, hashes, settings and code version."""
        return {r["key"]: _load(r) for r in store.rows("SELECT key, value FROM meta")}

    return app


def _load(row: dict[str, Any] | None) -> Any:
    return json.loads(row["value"]) if row else None


def _with_evidence(store: Store, complaint: dict[str, Any]) -> dict[str, Any]:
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
        "source_url": NHTSA.format(complaint["odino"]),
    }


def _errors(app: FastAPI) -> None:
    def reply(status: int, message: str, details: Any = None) -> JSONResponse:
        code = CODES.get(status, "ERROR")
        body = {"error": {"code": code, "message": message, "details": details}}
        return JSONResponse(body, status_code=status)

    @app.exception_handler(StarletteHTTPException)
    async def http(_: Request, error: StarletteHTTPException) -> JSONResponse:
        return reply(error.status_code, str(error.detail))

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, error: RequestValidationError) -> JSONResponse:
        fields = [
            {"field": ".".join(map(str, e["loc"][1:])), "problem": e["msg"]} for e in error.errors()
        ]
        return reply(422, "Some of the request is not valid.", fields)
