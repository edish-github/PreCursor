"""Combine readings into one decision per complaint. A complaint counts only when two models agree.

    first yes, second yes            -> COUNTED
    they differ                      -> a third model decides; it must say yes for it to count
    first no                         -> NOT_REPORTED
    anything else                    -> UNCLEAR, which never counts

The random audit of the first reader's "no" answers only measures its miss rate. It never adds a
complaint to the count, because only a sample was audited.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from precursor.quotes import Span
from precursor.reader.screen import Reading


@dataclass(frozen=True)
class Decision:
    incident_key: str
    text_sha256: str
    outcome: str  # COUNTED, NOT_REPORTED or UNCLEAR
    basis: str
    failure: Span | None
    condition: Span | None
    readings: tuple[Reading, ...]


def needs_second(first: Mapping[str, Reading]) -> list[str]:
    """Every narrative the first reader did not clearly reject."""
    return sorted(k for k, r in first.items() if r.raw_verdict != "no")


def needs_tie_breaker(first: Mapping[str, Reading], second: Mapping[str, Reading]) -> list[str]:
    return sorted(
        k for k in needs_second(first)
        if k in second and "yes" in (first[k].verdict, second[k].verdict)
        and first[k].verdict != second[k].verdict
    )  # fmt: skip


def decide(
    first: Mapping[str, Reading], second: Mapping[str, Reading], third: Mapping[str, Reading]
) -> dict[str, Decision]:
    decisions = {}
    asked = set(needs_second(first))
    for key, reading in first.items():
        given = [reading]
        if key not in asked:
            outcome, basis = "NOT_REPORTED", "FIRST_READER_NO"
        elif key not in second:
            outcome, basis = "UNCLEAR", "AWAITING_SECOND_READER"
        else:
            given.append(second[key])
            verdicts = (reading.verdict, second[key].verdict)
            if verdicts == ("yes", "yes"):
                outcome, basis = "COUNTED", "TWO_READERS_AGREE"
            elif "yes" not in verdicts:
                agreed = verdicts == ("no", "no") or verdicts == ("unclear", "no")
                outcome = "NOT_REPORTED" if agreed else "UNCLEAR"
                basis = "NO_READER_SAID_YES"
            elif key not in third:
                outcome, basis = "UNCLEAR", "AWAITING_TIE_BREAKER"
            else:
                given.append(third[key])
                yes = third[key].verdict == "yes"
                outcome = "COUNTED" if yes else "NOT_REPORTED"
                basis = "TIE_BREAKER_YES" if yes else "TIE_BREAKER_NOT_YES"
        # Quotes come from the first reader that said yes with exact words.
        source = next((r for r in given if r.verdict == "yes"), None)
        counted = outcome == "COUNTED" and source is not None
        decisions[key] = Decision(
            reading.incident_key, reading.text_sha256, outcome, basis,
            source.failure if counted and source else None,
            source.condition if counted and source else None,
            tuple(given),
        )  # fmt: skip
    return decisions


def counted_incidents(decisions: Mapping[str, Decision]) -> list[str]:
    """Each incident once, even when several of its narratives count."""
    return sorted({d.incident_key for d in decisions.values() if d.outcome == "COUNTED"})
