"""The HTTP API. It serves stored results and never calls a model."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from precursor.api import decisions, evidence, results, search, signals, words
from precursor.api.store import Store

DEFAULT_RESULTS = Path(__file__).resolve().parents[3] / "data" / "release" / "results.sqlite"
PAGES = Path(__file__).resolve().parents[3] / "web" / "dist"
POLICY = "default-src 'none'; frame-ancestors 'none'"
PAGE_POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self';"
    " img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'self';"
    " frame-ancestors 'none'"
)
YEAR = 31_536_000  # seconds
CODES = {
    403: "NOT_ALLOWED",
    404: "NOT_FOUND",
    405: "NOT_ALLOWED",
    409: "VERSION_CONFLICT",
    422: "VALIDATION",
}


def _keep_for(path: str) -> str:
    """Answers only change with a new deployment, which empties the host's shared cache."""
    if path.endswith("/decisions"):
        return "no-store"
    if path.startswith("/assets/"):
        return f"public, max-age={YEAR}, immutable"  # the name changes with the contents
    if path.startswith("/api/"):
        return f"public, max-age=300, s-maxage={YEAR}"
    return f"public, max-age=0, s-maxage={YEAR}, must-revalidate"


class Headers:
    """Written against ASGI directly: the framework's helper fails when a visitor leaves early."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope["path"]

        async def with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "no-referrer"
                if path.startswith("/api/v1"):
                    # Answers are data. Opened directly in a browser, they can load and run nothing.
                    headers["Content-Security-Policy"] = POLICY
                if scope["method"] == "GET" and message["status"] == 200:
                    headers["Cache-Control"] = _keep_for(path)
            await send(message)

        await self.app(scope, receive, with_headers)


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
    app.add_middleware(Headers)
    _errors(app)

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
    if PAGES.is_dir():
        _pages(app)
    return app


def _pages(app: FastAPI) -> None:
    """The interface. Every address without a file of its own opens it, and it finds its way."""
    app.mount("/assets", StaticFiles(directory=PAGES / "assets"))

    @app.get("/mark.svg", include_in_schema=False)
    @app.get("/share.jpg", include_in_schema=False)
    def picture(request: Request) -> Response:
        return FileResponse(PAGES / request.url.path[1:])

    @app.get("/{path:path}", include_in_schema=False)
    def interface(path: str) -> Response:
        if path.startswith("api/"):
            raise StarletteHTTPException(404, "There is nothing at this address.")
        # A new response each time: compressing one changes its headers for good.
        return FileResponse(PAGES / "index.html", headers={"Content-Security-Policy": PAGE_POLICY})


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
