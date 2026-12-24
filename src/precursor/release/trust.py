"""Numbers for the trust page: what was read, where models disagreed, what was thrown out."""

from __future__ import annotations

import json
from collections import Counter
from typing import Any

from scipy.stats import beta

from precursor.config import Config
from precursor.labels import score
from precursor.reader import attack
from precursor.reader.client import artifact_store, parse_reply
from precursor.reader.decide import needs_second
from precursor.reader.run import Stage, load_decisions, load_details, load_readings
from precursor.reader.screen import Reading
from precursor.signatures import Mechanism


def exact_interval(hits: int, total: int) -> tuple[float, float]:
    """Clopper-Pearson 95% interval for a share."""
    low = 0.0 if hits == 0 else float(beta.ppf(0.025, hits, total - hits + 1))
    high = 1.0 if hits == total else float(beta.ppf(0.975, hits + 1, total - hits))
    return low, high


def share(hits: int, total: int) -> dict[str, Any]:
    if total == 0:
        return {"hits": 0, "total": 0, "share": None, "low": None, "high": None}
    low, high = exact_interval(hits, total)
    return {"hits": hits, "total": total, "share": hits / total, "low": low, "high": high}


def measure(config: Config, mechanism: Mechanism) -> dict[str, Any]:
    stages = {
        s: load_readings(config, mechanism, s)
        for s in Stage
        if s not in (Stage.DETAIL, Stage.JOINED)
    }
    first, second = stages[Stage.SCREEN], stages[Stage.SECOND]
    decisions = load_decisions(config, mechanism)
    details = load_details(config, mechanism)
    joined = load_details(config, mechanism, Stage.JOINED)
    described = [*details.values(), *joined.values()]
    asked = [k for k in needs_second(first) if k in second]
    readings = [r for table in stages.values() for r in table.values()]
    attacks = attack.path(config, mechanism)
    return {
        "read": {s.value: len(t) for s, t in stages.items()}
        | {"detail": len(details), "joined": len(joined)},
        "outcomes": dict(Counter(d.outcome for d in decisions.values())),
        "bases": dict(Counter(d.basis for d in decisions.values())),
        "agreement": share(sum(first[k].verdict == second[k].verdict for k in asked), len(asked)),
        "filter_miss_rate": _yes_share(stages[Stage.REJECTS]),
        "first_reader_miss_rate": _yes_share(stages[Stage.AUDIT]),
        "quotes": _quotes(readings, described),
        "models": _models(config, readings, described),
        "labels": score(config, mechanism),
        "attack_test": json.loads(attacks.read_text()) if attacks.exists() else None,
    }


def _yes_share(readings: dict[str, Reading]) -> dict[str, Any]:
    return share(sum(r.verdict == "yes" for r in readings.values()), len(readings))


def _quotes(readings: list[Reading], details: list[Any]) -> dict[str, Any]:
    rejected = Counter(
        code.split(":", 1)[1]
        for item in [*readings, *details]
        for code in item.rejected
        if not code.startswith("verdict:")
    )
    accepted = sum((r.failure is not None) + (r.condition is not None) for r in readings)
    accepted += sum(len(d.marks) for d in details)
    return {"accepted": accepted, "rejected": dict(rejected)}


def _models(config: Config, readings: list[Reading], details: list[Any]) -> list[dict[str, Any]]:
    """Which model versions answered, taken from the stored replies themselves (AT-8)."""
    store = artifact_store(config)
    usage: dict[str, Counter[str]] = {}
    for artifact_id in {x.artifact_id for x in [*readings, *details]}:
        record = store.get(artifact_id)
        if record is None:
            raise LookupError(f"missing stored reply {artifact_id}")
        reply = parse_reply(record)
        usage.setdefault(reply.model_version or reply.model, Counter()).update(
            requests=1, input_tokens=reply.input_tokens, output_tokens=reply.output_tokens
        )
    return [{"model": m, **dict(c)} for m, c in sorted(usage.items())]
