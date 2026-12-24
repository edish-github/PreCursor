"""The dossier: fixed sentences filled from stored objects, each with the evidence behind it.

A sentence without a reference cannot be created. Nothing here is written by a model.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import date
from difflib import SequenceMatcher

from precursor.chains import Document, Link
from precursor.context import Peers, PublicEvent, Publicity
from precursor.reader.decide import Decision
from precursor.reader.detail import Detail
from precursor.recognition import RecallMatch
from precursor.signatures import Mechanism

LABELS = {
    "PROPULSION": "engine power", "ELECTRICAL_POWER": "electrical power",
    "IGNITION_KEY_CONTROL": "ignition key control", "TRANSMISSION_GEAR_CONTROL": "gear control",
    "STEERING_ASSIST": "power steering", "STEERING_CONTROL": "steering", "BRAKING": "brakes",
    "STABILITY_TRACTION": "stability control",
    "OCCUPANT_RESTRAINT_DEPLOYMENT": "airbag deployment", "SEAT_BELT_RESTRAINT": "seat belts",
    "ADAS_FUNCTION": "driver assistance", "STRUCTURAL_INTEGRITY": "structure",
    "DOOR_LATCHING": "door latching", "FUEL_CONTAINMENT": "fuel containment",
    "FIRE_CONTAINMENT": "fire containment", "VISIBILITY_LIGHTING": "lights and visibility",
    "DRIVER_INFORMATION": "gauges and warnings",
}  # fmt: skip
MONTHS = ("January February March April May June July August September October November"
          " December").split()  # fmt: skip


@dataclass(frozen=True)
class Baseline:
    kind: str
    label: str
    alone: str | None
    corrected: str | None
    complaints: int
    reports: int
    comparable: bool  # some of this signal's own complaints are filed under this label


@dataclass(frozen=True)
class SignalFacts:
    mechanism: Mechanism
    make: str
    family: str
    first_year: int
    last_year: int
    state: str
    codes: tuple[str, ...]
    alone: str | None
    corrected: str | None
    cohort_id: str
    complaints: int
    reports: int
    expected: float  # at the average rate of comparable vehicles
    reports_when_flagged: int | None
    first_month: str | None
    keys: tuple[str, ...]
    links: tuple[Link, ...]
    baselines: tuple[Baseline, ...]
    recall: RecallMatch | None
    known: tuple[str, ...]
    decisions: tuple[Decision, ...]
    details: tuple[Detail, ...]
    citations: tuple[tuple[str, str], ...]  # one counted complaint names another by number
    peers: Peers | None
    publicity: Publicity | None
    widely_known: PublicEvent | None  # when any owner could have heard of this failure

    @property
    def vehicle(self) -> str:
        years = str(self.first_year)
        if self.last_year != self.first_year:
            years += f" to {self.last_year}"
        return f"{years} {vehicle_name(self.make, self.family)}"

    @property
    def hypothesis(self) -> str:
        together = [
            LABELS[x.target] for x in self.links if x.type == "CO_REPORTED" and x.status == "ACTIVE"
        ]
        text = f"Owners of the {self.vehicle} report this failure: {self.mechanism.title.lower()}."
        if together:
            text += f" Some also report problems with {_join(together)} in the same complaint."
        return text


def statements(facts: SignalFacts) -> list[tuple[str, int, str, str]]:
    """(section, position, sentence, references as JSON)."""
    rows = []
    for section, make in (("FOR", _for), ("AGAINST", _against), ("LIMITS", _limits)):
        for position, (text, refs) in enumerate(make(facts), 1):
            if not refs:
                raise ValueError(f"a dossier sentence has no evidence behind it: {text}")
            rows.append((section, position, text, json.dumps(refs)))
    return rows


Sentence = tuple[str, list[dict[str, object]]]


def _with_mark(f: SignalFacts, kind: str) -> list[str]:
    return sorted({d.incident_key for d in f.details if any(m.kind == kind for m in d.marks)})


def _complaints(keys: list[str]) -> list[dict[str, object]]:
    return [{"type": "complaint", "id": k} for k in keys]


def _for(f: SignalFacts) -> Iterator[Sentence]:
    keys = list(f.keys)
    yield (
        f"{_count(len(keys), 'complaint')} about this model"
        f" {_verb(len(keys), 'describes', 'describe')} the failure in the owner's own words. At least two AI models agreed on each one.",
        _complaints(keys),
    )
    test: list[dict[str, object]] = [{"type": "test", "id": f.cohort_id}]
    if f.corrected:
        yield (
            f"By the end of {month(f.corrected)}, with"
            f" {_count(f.reports_when_flagged or 0, 'report')}, the {f.vehicle} stood out from"
            " comparable vehicles after correcting for every vehicle tested that month.",
            test,
        )
    elif f.alone:
        yield (
            f"By the end of {month(f.alone)} the {f.vehicle} crossed the single-test threshold. It"
            " never stood out after correcting for every vehicle tested.",
            test,
        )
    yield (
        f"The {f.vehicle} {_verb(f.reports, 'has', 'have')} {_count(f.reports, 'counted report')}."
        f" At the average rate of comparable vehicles it would have {_about(f.expected)}.",
        test,
    )
    for x in f.links:
        if x.type == "CO_REPORTED" and x.status == "ACTIVE":
            yield (
                f"{_count(len(x.incidents), 'complaint')} about this model"
                f" {_verb(len(x.incidents), 'describes', 'describe')} problems with both"
                f" {LABELS[x.source]} and {LABELS[x.target]} in the same complaint.",
                _complaints(list(x.incidents)),
            )
    moving = _with_mark(f, "MOVING")
    if moving:
        yield (
            f"{_count(len(moving), 'complaint')} {_verb(len(moving), 'says', 'say')} the vehicle"
            " was being driven at the time.",
            _complaints(moving),
        )
    if f.recall:
        yield (
            f"Recall {f.recall.campaign} later described this failure for this model. It became"
            f" public on {day(f.recall.visible_from)}.",
            [{"type": "recall", "id": f.recall.campaign}],
        )


def _against(f: SignalFacts) -> Iterator[Sentence]:
    """Every check runs for every signal, and the ones that find nothing are named."""
    checks = {
        "denials": _denials,
        "other causes": _other_causes,
        "disagreements between models": _disagreements,
        "repeated reports": _repeats,
        "component codes that did as well": _codes_as_good,
        "the same failure in similar vehicles": _similar_vehicles,
        "reports that followed publicity": _after_publicity,
        "links with too little support": _thin_links,
        "earlier recalls or repair bulletins": _already_public,
    }
    empty = []
    for name, check in checks.items():
        found = list(check(f))
        yield from found
        if not found:
            empty.append(name)
    if empty:
        yield (
            f"We also checked for {_join(empty)}, and found none.",
            [{"type": "test", "id": f.cohort_id}],
        )


def _denials(f: SignalFacts) -> Iterator[Sentence]:
    denied = sorted({d.incident_key for d in f.decisions if any(r.denied for r in d.readings)})
    if denied:
        yield (
            f"{_count(len(denied), 'complaint')} about this model explicitly"
            f" {_verb(len(denied), 'denies', 'deny')} it.",
            _complaints(denied),
        )


def _other_causes(f: SignalFacts) -> Iterator[Sentence]:
    other = _with_mark(f, "OTHER_CAUSE")
    if other:
        yield (
            f"{_count(len(other), 'counted complaint')} also"
            f" {_verb(len(other), 'mentions', 'mention')} another possible cause.",
            _complaints(other),
        )


def _disagreements(f: SignalFacts) -> Iterator[Sentence]:
    split = sorted({d.incident_key for d in f.decisions if d.basis.startswith("TIE_BREAKER")})
    if split:
        yield (
            f"The first two AI models disagreed on {_count(len(split), 'complaint')}. A third"
            " decided.",
            _complaints(split),
        )


def _repeats(f: SignalFacts) -> Iterator[Sentence]:
    if pairs := possible_duplicates(f):
        keys = sorted({k for pair in pairs for k in pair})
        yield (
            f"{_count(len(pairs), 'pair')} of counted complaints"
            f" {_verb(len(pairs), 'looks', 'look')} alike and may come from the same person. Both"
            " are still counted.",
            _complaints(keys),
        )
    if f.citations:
        keys = sorted({k for pair in f.citations for k in pair})
        n = len(f.citations)
        yield (
            f"{_count(n, 'counted complaint')} {_verb(n, 'names', 'name')} another one here by its"
            " NHTSA number. The writer may be the same person, or may have read the other report."
            " Both are still counted.",
            _complaints(keys),
        )


def _codes_as_good(f: SignalFacts) -> Iterator[Sentence]:
    for b in f.baselines:
        if b.comparable and b.corrected and f.corrected and b.corrected <= f.corrected:
            same = b.corrected == f.corrected
            when = "in the same month" if same else f"in {month(b.corrected)}"
            yield (
                f"NHTSA's own component code {b.label} flagged the same vehicles {when}, through the"
                " same test.",
                [{"type": "baseline", "id": b.label}],
            )


def _similar_vehicles(f: SignalFacts) -> Iterator[Sentence]:
    if f.peers is None or not f.peers.reports:
        return
    test: list[dict[str, object]] = [{"type": "test", "id": f.cohort_id}]
    yield (
        f"In the same period, owners of {_count(f.peers.models, 'other model')} from the same years"
        f" reported it too: {_count(f.peers.reports, 'report')} in {f.peers.complaints:,}"
        " complaints.",
        test,
    )
    if f.peers.higher:
        names = [vehicle_name(*v) for v in f.peers.higher[:3]]
        yield f"{_join(names)} had a larger share of such reports.", test


def _after_publicity(f: SignalFacts) -> Iterator[Sentence]:
    if f.publicity is None or not f.publicity.after:
        return
    event = f.publicity.event
    yield (
        f"{f.publicity.after} of the {_count(f.publicity.reports, 'report')} behind this result"
        f" arrived on or after {day(event.day)}, when {event.kind} {event.number} made the failure"
        " public. Publicity can prompt reports.",
        [{"type": event.kind, "id": event.number}],
    )


def _thin_links(f: SignalFacts) -> Iterator[Sentence]:
    for x in f.links:
        if x.type == "CO_REPORTED" and x.status != "ACTIVE":
            yield (
                f"Only {_count(len(x.incidents), 'complaint')} about this model"
                f" {_verb(len(x.incidents), 'mentions', 'mention')} problems with both"
                f" {LABELS[x.source]} and {LABELS[x.target]}. That is too few to call a pattern.",
                _complaints(list(x.incidents)),
            )
    reported = {x.target for x in f.links if x.type == "CO_REPORTED" and x.status == "ACTIVE"}
    first: dict[str, Document] = {}
    for x in sorted(f.links, key=_best_document):
        if x.document and x.target not in reported | {f.mechanism.function}:
            first.setdefault(x.target, x.document)
    by_document: dict[Document, list[str]] = {}
    for target, document in first.items():
        by_document.setdefault(replace(document, quote=""), []).append(LABELS[target])
    for document, targets in by_document.items():
        recall = document.kind == "RECALL_RECORD"
        source = f"recall {document.number}" if recall else document.title
        if not document.covers_vehicle:
            source += " about other vehicles"
        yield (
            f"The {'link' if len(targets) == 1 else 'links'} to {_join(sorted(targets))}"
            f" {_verb(len(targets), 'comes', 'come')} from {source}, not from a pattern in"
            " this model's complaints.",
            [{"type": "recall" if recall else "filing", "id": document.number}],
        )


def _best_document(link: Link) -> tuple[bool, date]:
    """This vehicle's own documents first, then the earliest."""
    if link.document is None:
        return True, date.max
    return not link.document.covers_vehicle, link.document.visible_from or date.max


def _already_public(f: SignalFacts) -> Iterator[Sentence]:
    if f.known:
        yield (
            f"This failure was already public when we flagged it: recall {_join(list(f.known))}.",
            [{"type": "recall", "id": k} for k in f.known],
        )
    documents = {x.document.number: x.document for x in f.links if x.document}
    for document in documents.values():
        if document.kind == "SERVICE_BULLETIN" and document.covers_vehicle:
            yield (
                f"The maker already described this failure to dealers in {document.title}. A"
                " bulletin is repair advice for dealers, not a recall.",
                [{"type": "filing", "id": document.number}],
            )


def _limits(f: SignalFacts) -> Iterator[Sentence]:
    refs: list[dict[str, object]] = [{"type": "mechanism", "id": f.mechanism.id}]
    yield f.mechanism.origin, refs
    last = f.mechanism.scope.visible_to
    if f.widely_known and last < f.widely_known.day:
        event = f.widely_known
        yield (
            f"The test only uses complaints public by {day(last)}. That is before {event.kind}"
            f" {event.number} made this failure widely known, so that news prompted none of them.",
            [{"type": event.kind, "id": event.number}],
        )
    yield (
        "Complaints are what owners reported. They are not verified, and they do not prove a defect"
        " or its cause.",
        refs,
    )
    yield (
        "This replay uses today's NHTSA files filtered by date. Some records may have been edited"
        " since.",
        refs,
    )


def vehicle_name(make: str, family: str) -> str:
    return f"{make} {family}".title().replace(" And ", " and ")


def possible_duplicates(f: SignalFacts) -> list[tuple[str, str]]:
    """Counted complaints whose quoted words are nearly the same."""
    quotes = {
        d.incident_key: _plain(f"{d.condition.quote if d.condition else ''} "
                               f"{d.failure.quote if d.failure else ''}")
        for d in f.decisions if d.outcome == "COUNTED"
    }  # fmt: skip
    keys = sorted(k for k, q in quotes.items() if len(q) >= 40)
    return [
        (a, b)
        for i, a in enumerate(keys)
        for b in keys[i + 1 :]
        if SequenceMatcher(None, quotes[a], quotes[b], autojunk=False).ratio() >= 0.9
    ]


def _plain(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def month(label: str) -> str:
    year, number = label.split("-")
    return f"{MONTHS[int(number) - 1]} {year}"


def day(value: date) -> str:
    return f"{value.day} {MONTHS[value.month - 1]} {value.year}"


def months_between(label: str, later: date) -> int:
    year, number = (int(x) for x in label.split("-"))
    return (later.year - year) * 12 + later.month - number


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


def _about(value: float) -> str:
    return "fewer than 0.1" if value < 0.1 else f"about {value:.1f}"


def _verb(n: int, one: str, many: str) -> str:
    return one if n == 1 else many


def _join(parts: list[str]) -> str:
    unique = list(Counter(parts))
    return unique[0] if len(unique) == 1 else f"{', '.join(unique[:-1])} and {unique[-1]}"
