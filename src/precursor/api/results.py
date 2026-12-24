"""Health, mechanisms, measurements, the benchmark and where every number comes from."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException

from precursor.api.store import Store


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "results_built_at": store.meta("built_at")}

    @api.get("/mechanisms")
    def mechanisms() -> dict[str, Any]:
        return {"items": store.rows("SELECT * FROM mechanism ORDER BY kind DESC, id")}

    @api.get("/taxonomy")
    def taxonomy() -> dict[str, Any]:
        """The fixed categories a failure is described with."""
        return {
            "version": store.meta("taxonomy"),
            "items": store.rows("SELECT * FROM taxonomy ORDER BY axis, node"),
        }

    @api.get("/trust")
    def trust(mechanism: str) -> dict[str, Any]:
        rows = store.rows("SELECT key, value FROM trust WHERE mechanism_id = ?", mechanism)
        if not rows:
            raise HTTPException(404, "There are no measurements for that mechanism.")
        return {r["key"]: json.loads(r["value"]) for r in rows}

    @api.get("/benchmark")
    def benchmark() -> dict[str, Any]:
        """Every drawn case in draw order, including misses and cases that were not run."""
        rows = store.rows("SELECT result FROM benchmark_case ORDER BY position")
        return {"protocol": "benchmark/protocol.md", "cases": [r["result"] for r in rows]}

    @api.get("/about")
    def about() -> dict[str, Any]:
        """Files, hashes, settings and code version behind these results."""
        rows = store.rows("SELECT key, value FROM meta")
        return {r["key"]: json.loads(r["value"]) for r in rows}

    return api
