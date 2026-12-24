"""Read whole sets of complaints, resumably, and keep the checked answers.

Stored replies are the record. The readings files are derived from them and can be rebuilt with
the replay client at any time.
"""

from __future__ import annotations

import itertools
import json
import random
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict
from enum import StrEnum
from pathlib import Path
from typing import Any

from precursor.chains import load_join
from precursor.config import Config, ReaderModel
from precursor.corpus import Complaint, connect, default_masker, mask, matching, narratives
from precursor.quotes import Span
from precursor.reader import detail, screen
from precursor.reader.client import (
    HostedClient,
    ModelClient,
    ReplayClient,
    Reply,
    Request,
    artifact_store,
)
from precursor.reader.decide import Decision, decide, needs_second, needs_tie_breaker
from precursor.reader.detail import Detail, Mark
from precursor.reader.pacing import run_all
from precursor.reader.screen import Item, Reading, batches
from precursor.signatures import Mechanism, Question

RETRY_BATCH = 10


class Stage(StrEnum):
    """In the order they run."""

    SCREEN = "screen"  # every candidate
    REJECTS = "rejects"  # a random sample the filter skipped, to measure its miss rate
    SECOND = "second"  # another model checks everything not clearly rejected
    AUDIT = "audit"  # another model checks a random sample of the first reader's "no" answers
    TIE_BREAKER = "tie_breaker"  # a third model settles disagreements
    DETAIL = "detail"  # what else the counted complaints report
    JOINED = "joined"  # complaints that may describe two failures at once, whatever their cause


def readings_path(config: Config, mechanism: Question, stage: str) -> Path:
    return config.data / "work" / "readings" / f"{mechanism.id}-v{mechanism.version}.{stage}.jsonl"


def client_for(config: Config, *, replay: bool) -> ModelClient:
    store = artifact_store(config)
    return ReplayClient(store) if replay else HostedClient(store, config.reader.timeout_seconds)


def candidates(config: Config, mechanism: Mechanism) -> list[Complaint]:
    with connect(config) as con:
        limit = mechanism.read_limit or 0
        return list(narratives(con, mechanism, candidates=True, limit=limit, seed=config.seed))


def rejects(config: Config, mechanism: Mechanism) -> list[Complaint]:
    with connect(config) as con:
        return list(
            narratives(
                con, mechanism, candidates=False, limit=config.reader.reject_sample,
                seed=config.seed,
            )
        )  # fmt: skip


def run_stage(
    config: Config,
    client: ModelClient,
    mechanism: Mechanism,
    stage: Stage,
    log: Callable[[str], None],
) -> dict[str, Any]:
    readers = config.reader
    screener, second, third = readers.screen, readers.second, readers.tie_breaker
    if mechanism.is_benchmark:
        screener, second = readers.benchmark_screen, readers.benchmark_second
        if mechanism.id not in readers.benchmark_shared_tie_breaker:
            third = readers.benchmark_tie_breaker
    if stage is Stage.REJECTS:
        return read(config, client, screener, mechanism, rejects(config, mechanism), stage, log)
    if stage is Stage.JOINED:
        join = load_join(mechanism.id)
        if join is None:
            raise RuntimeError(f"config/joins.yaml has no entry for {mechanism.id}")
        with connect(config) as con:
            chosen = matching(con, mechanism, join.all_of)
        return read_detail(config, client, readers.detail, mechanism, chosen, stage, log)
    everything = candidates(config, mechanism)
    if stage is Stage.SCREEN:
        return read(config, client, screener, mechanism, everything, stage, log)

    first = load_readings(config, mechanism, Stage.SCREEN)
    if not first:
        raise RuntimeError("run the screen stage first")
    if stage is Stage.AUDIT and unread(first, everything):
        raise RuntimeError("finish the screen stage first, or the sample would not be random")
    if stage is Stage.SECOND:
        wanted, reader = needs_second(first), second
    elif stage is Stage.AUDIT:
        negatives = sorted(k for k, r in first.items() if r.raw_verdict == "no")
        size = min(readers.negative_audit, len(negatives))
        wanted = random.Random(config.seed).sample(negatives, size)  # noqa: S311
        reader = second
    elif stage is Stage.TIE_BREAKER:
        wanted = needs_tie_breaker(first, load_readings(config, mechanism, Stage.SECOND))
        reader = third
    else:
        decisions = load_decisions(config, mechanism)
        wanted = [k for k, d in decisions.items() if d.outcome == "COUNTED"]
        reader = readers.detail
    keys = set(wanted)
    chosen = [c for c in everything if _key(c) in keys]
    if stage is Stage.DETAIL:
        return read_detail(config, client, reader, mechanism, chosen, stage, log)
    return read(config, client, reader, mechanism, chosen, stage, log)


def unread(first: Mapping[str, Reading], everything: list[Complaint]) -> int:
    return sum(_key(c) not in first for c in everything)


def fully_read(config: Config, mechanism: Mechanism) -> bool:
    """Every candidate has a final decision, so results built on them are complete."""
    first = load_readings(config, mechanism, Stage.SCREEN)
    waiting = ("AWAITING_SECOND_READER", "AWAITING_TIE_BREAKER")
    return not unread(first, candidates(config, mechanism)) and not any(
        d.basis in waiting for d in load_decisions(config, mechanism).values()
    )


def load_decisions(config: Config, mechanism: Mechanism) -> dict[str, Decision]:
    return decide(
        *(
            load_readings(config, mechanism, stage)
            for stage in (Stage.SCREEN, Stage.SECOND, Stage.TIE_BREAKER)
        )
    )


def read(
    config: Config,
    client: ModelClient,
    reader: ReaderModel,
    mechanism: Question,
    complaints: list[Complaint],
    stage: str,
    log: Callable[[str], None],
) -> dict[str, Any]:
    """Verdict on the mechanism for each complaint, written to the stage's readings file."""
    readings, summary = _ask(
        config, client, reader, mechanism, complaints, stage, log,
        lambda batch: screen.build_request(reader.model, mechanism, batch, reader.thinking),
        lambda reply, batch: screen.check(reply, batch, mechanism),
    )  # fmt: skip
    _write(readings_path(config, mechanism, stage), readings)
    return summary | {
        "raw_verdicts": dict(Counter(r.raw_verdict for r in readings)),
        "verdicts": dict(Counter(r.verdict for r in readings)),
        "rejected": dict(Counter(code for r in readings for code in r.rejected)),
    }


def read_detail(
    config: Config,
    client: ModelClient,
    reader: ReaderModel,
    mechanism: Mechanism,
    complaints: list[Complaint],
    stage: str,
    log: Callable[[str], None],
) -> dict[str, Any]:
    """Everything else each confirmed complaint reports."""
    details, summary = _ask(
        config, client, reader, mechanism, complaints, stage, log,
        lambda batch: detail.build_request(reader.model, batch, reader.thinking),
        detail.check,
    )  # fmt: skip
    _write(readings_path(config, mechanism, stage), details)
    return summary | {
        "marks": dict(Counter(m.kind for d in details for m in d.marks)),
        "rejected": dict(Counter(code for d in details for code in d.rejected)),
    }


def _ask[T: (Reading, Detail)](
    config: Config,
    client: ModelClient,
    reader: ReaderModel,
    mechanism: Question,
    complaints: list[Complaint],
    stage: str,
    log: Callable[[str], None],
    build: Callable[[list[Item]], Request],
    check: Callable[[Reply, list[Item]], tuple[list[T], list[Item]]],
) -> tuple[list[T], dict[str, Any]]:
    """Send everything in batches, then give anything skipped one more try in smaller ones.

    Batches are written down before they are sent. When a stage runs again with more complaints,
    earlier batches are reused as they were and only the new complaints form new ones.
    """
    masker = default_masker()
    items = {_key(c): Item(c, mask(masker, c)) for c in complaints}
    plan = BatchPlan(plan_path(config, mechanism, stage), reader.model)
    results: dict[str, T] = {}
    skipped: set[str] = set()
    requests_done = tokens = 0
    wasted: Counter[str] = Counter()
    stopped = None

    def send(groups: list[list[Item]]) -> None:
        nonlocal requests_done, tokens, stopped
        requests = [build(g) for g in groups]
        outcome = run_all(
            client, requests, per_minute=reader.per_minute,
            on_reply=_progress(stage, len(requests), log),
        )  # fmt: skip
        stopped = outcome.stopped
        requests_done += len(outcome.replies)
        tokens += sum(r.input_tokens + r.output_tokens for r in outcome.replies.values())
        wasted.update(outcome.wasted)
        for request, group in zip(requests, groups, strict=True):
            if reply := outcome.replies.get(request.id):
                good, missing = check(reply, group)
                results.update({f"{r.incident_key}|{r.text_sha256}": r for r in good})
                skipped.update(_key(i.complaint) for i in missing)

    def send_new(pending: list[Item], size: int) -> None:
        if pending and not stopped:
            groups = batches(pending, size, config.seed + plan.rounds)
            plan.add([[_key(i.complaint) for i in g] for g in groups])
            send(groups)

    # A batch that got no reply at all is sent again as it was, on this run or the next.
    send([[items[k] for k in batch] for batch in plan.batches if items.keys() >= set(batch)])
    planned = {k for batch in plan.batches for k in batch}
    send_new([i for k, i in items.items() if k not in planned], reader.batch_size)
    send_new(
        [i for k, i in items.items() if k in skipped and k not in results],
        min(RETRY_BATCH, reader.batch_size),
    )
    ordered = [results[k] for k in sorted(results)]
    return ordered, {
        "stage": stage, "model": reader.model, "complaints": len(complaints),
        "requests": requests_done, "tokens": tokens, "read": len(results),
        "unread": len(items) - len(results), "stopped": stopped, "wasted": dict(wasted),
    }  # fmt: skip


def _key(complaint: Complaint) -> str:
    return f"{complaint.incident_key}|{complaint.text_sha256}"


def plan_path(config: Config, mechanism: Question, stage: str) -> Path:
    return config.data / "work" / "plans" / f"{mechanism.id}-v{mechanism.version}.{stage}.jsonl"


class BatchPlan:
    """Which complaints were sent together, so stored replies can be found again."""

    def __init__(self, path: Path, model: str) -> None:
        self.path, self.model = path, model
        lines = path.read_text().splitlines() if path.exists() else []
        rounds = [r for r in map(json.loads, lines) if r["model"] == model]
        self.rounds = len(rounds)
        self.batches: list[list[str]] = [b for r in rounds for b in r["batches"]]

    def add(self, groups: list[list[str]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a") as f:
            f.write(json.dumps({"model": self.model, "batches": groups}) + "\n")
        self.rounds += 1
        self.batches += groups


def _progress(stage: str, total: int, log: Callable[[str], None]) -> Callable[[Reply], None]:
    count = itertools.count(1)

    def report(_: Reply) -> None:
        done = next(count)
        if done % 25 == 0 or done == total:
            log(f"{stage}: {done}/{total} requests")

    return report


def _write(path: Path, records: Sequence[Reading | Detail]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(asdict(r), sort_keys=True) + "\n" for r in records))


def load_readings(config: Config, mechanism: Question, stage: str) -> dict[str, Reading]:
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


def load_details(
    config: Config, mechanism: Mechanism, stage: Stage = Stage.DETAIL
) -> dict[str, Detail]:
    path = readings_path(config, mechanism, stage)
    if not path.exists():
        return {}
    found = {}
    for line in path.read_text().splitlines():
        raw = json.loads(line)
        marks = tuple(Mark(m["kind"], m["value"], Span(**m["span"])) for m in raw["marks"])
        item = Detail(**{**raw, "marks": marks, "rejected": tuple(raw["rejected"])})
        found[f"{item.incident_key}|{item.text_sha256}"] = item
    return found
