"""Run records: what ran, on which inputs, with which settings and code."""

from __future__ import annotations

import json
import subprocess
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

from precursor.config import ROOT, Config


def code_version() -> str:
    def git(*args: str) -> str:
        done = subprocess.run(  # noqa: S603
            ["git", *args],  # noqa: S607
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        return done.stdout.strip()

    commit = git("rev-parse", "HEAD") or "uncommitted"
    return commit + ("+dirty" if git("status", "--porcelain") else "")


@contextmanager
def record_run(config: Config, kind: str, **inputs: Any) -> Iterator[dict[str, Any]]:
    """Append one line to data/runs.jsonl whether the run succeeds or fails."""
    started = time.monotonic()
    run: dict[str, Any] = {
        "run_id": str(uuid.uuid4()),
        "kind": kind,
        "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "code": code_version(),
        "config_sha256": config.digest,
        "seed": config.seed,
        "inputs": inputs,
        "metrics": {},
        "status": "OK",
    }
    try:
        yield run
    except BaseException as error:
        run["status"] = "FAILED"
        run["error"] = f"{type(error).__name__}: {error}"[:500]
        raise
    finally:
        run["seconds"] = round(time.monotonic() - started, 1)
        config.data.mkdir(parents=True, exist_ok=True)
        with (config.data / "runs.jsonl").open("a") as f:
            f.write(json.dumps(run, sort_keys=True, default=str) + "\n")
