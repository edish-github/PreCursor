"""Read whole sets of complaints, resumably, and keep the checked answers.

Stored replies are the record. The readings files are derived from them and can be rebuilt with
the replay client at any time.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from precursor.config import Config, ReaderModel
from precursor.corpus import Complaint, connect, default_masker, mask, narratives
from precursor.quotes import Span
from precursor.reader.client import HostedClient, ModelClient, ReplayClient, artifact_store
from precursor.reader.pacing import run_all
from precursor.reader.screen import Item, Reading, batches, build_request, check
from precursor.signatures import Mechanism

RETRY_BATCH = 10


def readings_path(config: Config, mechanism: Mechanism, stage: str) -> Path:
    return config.data / "work" / "readings" / f"{mechanism.id}-v{mechanism.version}.{stage}.jsonl"


def client_for(config: Config, *, replay: bool) -> ModelClient:
    store = artifact_store(config)
    return ReplayClient(store) if replay else HostedClient(store, config.reader.timeout_seconds)


def candidates(config: Config, mechanism: Mechanism) -> list[Complaint]:
    with connect(config) as con:
        return list(narratives(con, mechanism, candidates=True))


def rejects(config: Config, mechanism: Mechanism) -> list[Complaint]:
    with connect(config) as con:
        return list(
            narratives(
                con, mechanism, candidates=False, limit=config.reader.reject_sample,
                seed=config.seed,
            )
        )  # fmt: skip


def read(
    config: Config,
    client: ModelClient,
    reader: ReaderModel,
    mechanism: Mechanism,
    complaints: list[Complaint],
    stage: str,
    log: Callable[[str], None],
) -> dict[str, Any]:
    masker = default_masker()
    items = [Item(c, mask(masker, c)) for c in complaints]
    readings: list[Reading] = []
    summary: dict[str, Any] = {"stage": stage, "model": reader.model, "complaints": len(items)}

    pending, stopped = items, None
    for size in (reader.batch_size, RETRY_BATCH):
        if not pending or stopped:
            break
        groups = batches(pending, size, config.seed)
        requests = [build_request(reader.model, mechanism, g, reader.thinking) for g in groups]
        done = 0

        def progress(_: object, total: int = len(requests)) -> None:
            nonlocal done
            done += 1
            if done % 25 == 0 or done == total:
                log(f"{stage}: {done}/{total} requests")

        outcome = run_all(client, requests, per_minute=reader.per_minute, on_reply=progress)
        stopped = outcome.stopped
        summary["requests"] = summary.get("requests", 0) + len(outcome.replies)
        summary["tokens"] = summary.get("tokens", 0) + sum(
            r.input_tokens + r.output_tokens for r in outcome.replies.values()
        )
        pending = []
        for request, group in zip(requests, groups, strict=True):
            reply = outcome.replies.get(request.id)
            if reply is None:
                pending += group
            else:
                good, missing = check(reply, group, mechanism)
                readings += good
                pending += missing

    path = readings_path(config, mechanism, stage)
    path.parent.mkdir(parents=True, exist_ok=True)
    readings.sort(key=lambda r: (r.incident_key, r.text_sha256))
    path.write_text("".join(json.dumps(asdict(r), sort_keys=True) + "\n" for r in readings))
    summary |= {
        "read": len(readings),
        "unread": len(pending),
        "stopped": stopped,
        "raw_verdicts": dict(Counter(r.raw_verdict for r in readings)),
        "verdicts": dict(Counter(r.verdict for r in readings)),
        "rejected": dict(Counter(code for r in readings for code in r.rejected)),
    }
    return summary


def load_readings(config: Config, mechanism: Mechanism, stage: str) -> dict[str, Reading]:
    """Readings by narrative hash and incident."""
    path = readings_path(config, mechanism, stage)
    if not path.exists():
        return {}
    found = {}
    for line in path.read_text().splitlines():
        raw = json.loads(line)
        for name in ("failure", "condition"):
            raw[name] = Span(**raw[name]) if raw[name] else None
        raw["rejected"] = tuple(raw["rejected"])
        reading = Reading(**raw)
        found[f"{reading.incident_key}|{reading.text_sha256}"] = reading
    return found
