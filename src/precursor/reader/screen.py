"""First reading: does this complaint report the mechanism, and in which exact words?"""

from __future__ import annotations

import json
import random
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from precursor.config import ROOT
from precursor.corpus import Complaint
from precursor.masking import Masked
from precursor.quotes import Span, locate
from precursor.reader.client import Reply, Request
from precursor.signatures import Mechanism, load_taxonomy

PROMPT_VERSION = "screen-v1"
VERDICTS = ("yes", "no", "unclear")


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    n: int
    verdict: str
    denied: bool
    failure_quote: str
    condition_quote: str


@dataclass(frozen=True)
class Item:
    complaint: Complaint
    masked: Masked


@dataclass(frozen=True)
class Reading:
    """One model's checked answer about one narrative."""

    incident_key: str
    text_sha256: str
    model: str
    artifact_id: str
    raw_verdict: str
    verdict: str  # after the quote check: a "yes" without exact quotes becomes "unclear"
    denied: bool
    failure: Span | None
    condition: Span | None
    rejected: tuple[str, ...]


def schema() -> dict[str, Any]:
    entry = {
        "type": "object",
        "properties": {
            "n": {"type": "integer"},
            "verdict": {"type": "string", "enum": list(VERDICTS)},
            "denied": {"type": "boolean"},
            "failure_quote": {"type": "string"},
            "condition_quote": {"type": "string"},
        },
        "required": ["n", "verdict", "denied", "failure_quote", "condition_quote"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {"answers": {"type": "array", "items": entry}},
        "required": ["answers"],
        "additionalProperties": False,
    }


def system_prompt(mechanism: Mechanism) -> str:
    condition = "the circumstances"
    if mechanism.condition:
        node = load_taxonomy(mechanism.taxonomy).axes["CONDITION"].nodes[mechanism.condition]
        condition = f"this circumstance: {node.definition.rstrip('.')}"
    return (
        (ROOT / "prompts" / f"{PROMPT_VERSION}.md")
        .read_text()
        .format(
            definition=mechanism.definition,
            includes="\n".join(f"- {x}" for x in mechanism.includes),
            excludes="\n".join(f"- {x}" for x in mechanism.excludes),
            condition=condition,
        )
    )


def batches(items: Iterable[Item], size: int, seed: int) -> list[list[Item]]:
    """Shuffled, so each request mixes vehicles and dates. Same input and seed, same batches."""
    ordered = sorted(items, key=lambda i: (i.complaint.incident_key, i.complaint.text_sha256))
    random.Random(seed).shuffle(ordered)  # noqa: S311
    return [ordered[i : i + size] for i in range(0, len(ordered), size)]


def complaint_block(batch: Sequence[Item]) -> str:
    return "\n\n".join(
        f'<complaint n="{n}">\n{_contained(item.masked.text)}\n</complaint>'
        for n, item in enumerate(batch, 1)
    )


def _contained(text: str) -> str:
    """A complaint must not be able to end its own tag and pose as something else."""
    return re.sub(r"<(?=\s*/?\s*complaint)", "(", text, flags=re.IGNORECASE)


def build_request(
    model: str, mechanism: Mechanism, batch: Sequence[Item], thinking: str | None = None
) -> Request:
    return Request(
        model=model,
        prompt_version=PROMPT_VERSION,
        system=system_prompt(mechanism),
        user=complaint_block(batch),
        schema=schema(),
        max_output_tokens=2000 + 220 * len(batch) + (12000 if thinking else 0),
        thinking=thinking,
    )


def check(
    reply: Reply, batch: Sequence[Item], mechanism: Mechanism
) -> tuple[list[Reading], list[Item]]:
    """(readings, items the model skipped or answered twice). Nothing is trusted unchecked."""
    try:
        answers = [Answer.model_validate(a) for a in json.loads(reply.text)["answers"]]
    except (ValueError, KeyError, TypeError, ValidationError):
        return [], list(batch)
    by_number: dict[int, list[Answer]] = {}
    for answer in answers:
        by_number.setdefault(answer.n, []).append(answer)
    readings, missing = [], []
    for n, item in enumerate(batch, 1):
        given = by_number.get(n, [])
        if len(given) != 1 or given[0].verdict not in VERDICTS:
            missing.append(item)
        else:
            readings.append(_verify(reply, item, given[0], mechanism))
    return readings, missing


def _verify(reply: Reply, item: Item, answer: Answer, mechanism: Mechanism) -> Reading:
    rejected: list[str] = []

    def find(quote: str, name: str) -> Span | None:
        if not quote.strip():
            return None
        found = locate(quote, item.masked)
        if isinstance(found, str):
            rejected.append(f"{name}:{found}")
            return None
        return found

    failure = find(answer.failure_quote, "failure")
    condition = find(answer.condition_quote, "condition")
    verdict = answer.verdict
    if verdict == "yes":
        if answer.denied:
            verdict = "unclear"
            rejected.append("verdict:YES_BUT_DENIED")
        if failure is None or (mechanism.condition and condition is None):
            verdict = "unclear"
            rejected.append("verdict:NO_EXACT_QUOTE")
    return Reading(
        item.complaint.incident_key,
        item.complaint.text_sha256,
        reply.model,
        reply.artifact_id,
        answer.verdict,
        verdict,
        answer.denied,
        failure,
        condition,
        tuple(rejected),
    )
