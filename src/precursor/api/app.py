"""The HTTP API. It serves stored results and never calls a model."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from precursor.api import decisions, evidence, results, search, signals, words
from precursor.api.store import Store

DEFAULT_RESULTS = Path(__file__).resolve().parents[3] / "data" / "release" / "results.sqlite"
POLICY = "default-src 'none'; frame-ancestors 'none'"
CODES = {
    403: "NOT_ALLOWED",
    404: "NOT_FOUND",
    405: "NOT_ALLOWED",
    409: "VERSION_CONFLICT",
    422: "VALIDATION",
}


def create_app(results_file: Path | None = None, decisions_file: Path | None = None) -> FastAPI:
    """Decisions are saved only when a file is given, which the hosted site never does."""
    results_file = results_file or Path(os.environ.get("PRECURSOR_RESULTS", DEFAULT_RESULTS))
    store = Store(results_file)
    if decisions_file is None and (named := os.environ.get("PRECURSOR_DECISIONS")):
        decisions_file = Path(named)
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
        path = request.url.path
        if path.startswith("/api/v1"):
            # Answers are data. Opened directly in a browser, they can load and run nothing.
            response.headers["Content-Security-Policy"] = POLICY
        if request.method == "GET" and path.startswith("/api/v1") and response.status_code == 200:
            # Results only change with a new deployment, which empties the host's shared cache.
            shared = "public, max-age=300, s-maxage=86400"
            fresh = "no-store" if path.endswith("/decisions") else shared
            response.headers["Cache-Control"] = fresh
        return response

    for router in (
        results.router(store),
        signals.router(store),
        evidence.router(store),
        search.router(store),
        decisions.router(store, decisions_file),
        words.router(store, results_file.parent / "search"),
        words.watchlist_router(results_file.parent / "search"),
        words.official_router(results_file.parent / "search"),
    ):
        app.include_router(router, prefix="/api/v1")
    return app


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

    @app.exception_handler(Exception)
    async def unexpected(_: Request, __: Exception) -> JSONResponse:
        return reply(500, "Something went wrong on our side. The stored results are not affected.")
