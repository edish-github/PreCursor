"""Detailed reading of confirmed complaints: what else failed, in what order, and who said what."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from precursor.config import ROOT
from precursor.quotes import Span, locate
from precursor.reader.client import Reply, Request
from precursor.reader.screen import Item, complaint_block
from precursor.signatures import load_taxonomy

PROMPT_VERSION = "detail-v1"
NONE = "NONE_OF_THESE"
WHO = ("DEALER", "MANUFACTURER", "MECHANIC", "AGENCY")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Failure(Strict):
    function: str
    mode: str
    quote: str


class Order(Strict):
    first: str
    second: str
    quote: str


class Consequence(Strict):
    id: str
    quote: str


class Response(Strict):
    who: str
    quote: str


class Answer(Strict):
    n: int
    failures: list[Failure]
    order: list[Order]
    moving_quote: str
    consequences: list[Consequence]
    responses: list[Response]
    other_cause_quote: str
    first_person_quote: str


@dataclass(frozen=True)
class Mark:
    """One fact with the owner's exact words."""

    kind: str  # FAILURE, ORDER, MOVING, CONSEQUENCE, RESPONSE, OTHER_CAUSE, FIRST_PERSON
    value: str
    span: Span


@dataclass(frozen=True)
class Detail:
    incident_key: str
    text_sha256: str
    model: str
    artifact_id: str
    marks: tuple[Mark, ...]
    rejected: tuple[str, ...]


def schema() -> dict[str, Any]:
    taxonomy = load_taxonomy()
    functions = [*taxonomy.ids("FUNCTION"), NONE]
    text = {"type": "string"}

    def one_of(values: Sequence[str]) -> dict[str, Any]:
        return {"type": "string", "enum": list(values)}

    def record(**fields: Any) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": fields,
            "required": list(fields),
            "additionalProperties": False,
        }

    def many(**fields: Any) -> dict[str, Any]:
        return {"type": "array", "items": record(**fields)}

    entry = record(
        n={"type": "integer"},
        failures=many(
            function=one_of(functions), mode=one_of([*taxonomy.ids("MODE"), NONE]), quote=text
        ),
        order=many(first=one_of(functions), second=one_of(functions), quote=text),
        moving_quote=text,
        consequences=many(id=one_of(taxonomy.ids("CONSEQUENCE")), quote=text),
        responses=many(who=one_of(WHO), quote=text),
        other_cause_quote=text,
        first_person_quote=text,
    )
    return record(answers={"type": "array", "items": entry})


def system_prompt() -> str:
    taxonomy = load_taxonomy()

    def describe(axis: str) -> str:
        lines = []
        for name, node in taxonomy.axes[axis].nodes.items():
            extra = f" Includes: {node.includes}" if node.includes else ""
            extra += f" Not: {node.excludes}" if node.excludes else ""
            lines.append(f"- {name}: {node.definition}{extra}")
        return "\n".join(lines)

    return (
        (ROOT / "prompts" / f"{PROMPT_VERSION}.md")
        .read_text()
        .format(
            functions=describe("FUNCTION"),
            modes=describe("MODE"),
            consequences=describe("CONSEQUENCE"),
        )
    )


def build_request(model: str, batch: Sequence[Item], thinking: str | None = None) -> Request:
    return Request(
        model=model,
        prompt_version=PROMPT_VERSION,
        system=system_prompt(),
        user=complaint_block(batch),
        schema=schema(),
        max_output_tokens=3000 + 900 * len(batch) + (16000 if thinking else 0),
        thinking=thinking,
    )


def check(reply: Reply, batch: Sequence[Item]) -> tuple[list[Detail], list[Item]]:
    """(details, items the model skipped or answered twice)."""
    try:
        answers = [Answer.model_validate(a) for a in json.loads(reply.text)["answers"]]
    except (ValueError, KeyError, TypeError, ValidationError):
        return [], list(batch)
    by_number: dict[int, list[Answer]] = {}
    for answer in answers:
        by_number.setdefault(answer.n, []).append(answer)
    details, missing = [], []
    for n, item in enumerate(batch, 1):
        given = by_number.get(n, [])
        if len(given) == 1:
            details.append(_verify(reply, item, given[0]))
        else:
            missing.append(item)
    return details, missing


def _verify(reply: Reply, item: Item, answer: Answer) -> Detail:
    marks: list[Mark] = []
    rejected: list[str] = []
    claims = [
        *(("FAILURE", f"{f.function}:{f.mode}", f.quote) for f in answer.failures),
        *(("ORDER", f"{o.first}>{o.second}", o.quote) for o in answer.order),
        ("MOVING", "", answer.moving_quote),
        *(("CONSEQUENCE", c.id, c.quote) for c in answer.consequences),
        *(("RESPONSE", r.who, r.quote) for r in answer.responses),
        ("OTHER_CAUSE", "", answer.other_cause_quote),
        ("FIRST_PERSON", "", answer.first_person_quote),
    ]
    for kind, value, quote in claims:
        if not quote.strip():
            continue
        found = locate(quote, item.masked)
        if isinstance(found, str):
            rejected.append(f"{kind}:{found}")
        else:
            marks.append(Mark(kind, value, found))
    return Detail(
        item.complaint.incident_key, item.complaint.text_sha256, reply.model, reply.artifact_id,
        tuple(marks), tuple(rejected),
    )  # fmt: skip
