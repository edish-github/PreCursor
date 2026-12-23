"""Hide which vehicle a complaint is about, and strip personal details, before any AI call.

The mask is reversible: an ordered list of segments rebuilds the original exactly, so a quote
taken from the masked text can be mapped back to the owner's exact words.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cached_property

MONTHS = (
    "JAN(?:UARY)?|FEB(?:RUARY)?|MAR(?:CH)?|APR(?:IL)?|MAY|JUNE?|JULY?|AUG(?:UST)?|"
    "SEPT?(?:EMBER)?|OCT(?:OBER)?|NOV(?:EMBER)?|DEC(?:EMBER)?"
)
# Order matters: earlier patterns win where two overlap.
FIXED_PATTERNS = (
    ("EMAIL", r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
    ("VIN", r"\bVIN\b[^A-Z0-9]{0,6}(?:(?:NUMBER|NO|IS)\b[^A-Z0-9]{0,4}){0,2}"
            r"[A-Z0-9*]*\d[A-Z0-9*]{4,}"),
    ("VIN", r"\b(?=[A-HJ-NPR-Z0-9]{0,16}\d)(?=[A-HJ-NPR-Z0-9]{0,16}[A-Z])[A-HJ-NPR-Z0-9]{17}\b"),
    ("PHONE", r"(?<!\d)(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]{0,2}\d{3}[\s.-]\d{4}(?!\d)"),
    ("PHONE", r"(?<!\d)\d{10,11}(?!\d)"),
    ("CAMPAIGN", r"\b\d{2}\s?[VETCI]\s?-?\s?\d{3}(?:\.?\d{3})?\b"),
    ("CAMPAIGN", r"\b(?:PE|EA|DP|RQ|AQ|IE)\s?-?\s?\d{2}-?\d{3}\b"),
    ("DATE", r"\b\d{1,2}\s?[/-]\s?\d{1,2}\s?[/-]\s?(?:\d{4}|\d{2})\b"),
    ("DATE", rf"\b(?:{MONTHS})\.?\s+\d{{1,2}}(?:ST|ND|RD|TH)?(?:\s*,?\s*(?:19|20)\d{{2}})?\b"),
    ("DATE", rf"\b(?:{MONTHS})\.?\s*(?:OF\s+)?,?\s*(?:19|20)\d{{2}}\b"),
    ("ODI", r"\b1[01]\d{6}\b"),
    ("YEAR", r"(?<!\d)(?:19[5-9]\d|20[0-4]\d)(?!\d)"),
)  # fmt: skip
MAKER_NAMES = (
    "GENERAL MOTORS", "GM", "GMC", "CHEVY", "CHEVROLET", "VW", "VOLKSWAGEN", "DAIMLER CHRYSLER",
    "DAIMLERCHRYSLER", "CHRYSLER", "DODGE", "JEEP", "MERCEDES BENZ", "MERCEDES", "BENZ", "TOYOTA",
    "HONDA", "FORD", "NISSAN", "SUBARU", "SATURN", "PONTIAC", "BUICK", "OLDSMOBILE", "CADILLAC",
    "HUMMER", "SAAB", "LINCOLN", "MERCURY", "MAZDA", "HYUNDAI", "KIA", "MITSUBISHI", "SUZUKI",
    "ISUZU", "ACURA", "LEXUS", "INFINITI", "SCION", "AUDI", "BMW", "PORSCHE", "VOLVO", "JAGUAR",
    "LAND ROVER", "RANGE ROVER", "ROVER", "FIAT", "TESLA", "FCA", "STELLANTIS",
)  # fmt: skip


@dataclass(frozen=True)
class Segment:
    kind: str  # COPY or REPLACED
    orig_start: int
    orig_end: int
    masked_start: int
    masked_end: int


@dataclass(frozen=True)
class Masked:
    original: str
    text: str
    segments: tuple[Segment, ...]

    def rebuild(self) -> str:
        return "".join(
            self.text[s.masked_start : s.masked_end]
            if s.kind == "COPY"
            else self.original[s.orig_start : s.orig_end]
            for s in self.segments
        )

    def to_original(self, start: int, end: int) -> tuple[int, int] | None:
        """Map a masked range to the original. None when an end falls inside a token."""
        first = self._edge(start, opening=True)
        last = self._edge(end, opening=False)
        return None if first is None or last is None else (first, last)

    def _edge(self, position: int, *, opening: bool) -> int | None:
        for s in self.segments:
            if s.kind == "COPY" and s.masked_start <= position <= s.masked_end:
                if opening and position == s.masked_end and s is not self.segments[-1]:
                    continue
                return s.orig_start + position - s.masked_start
            if s.kind == "REPLACED":
                if opening and position == s.masked_start:
                    return s.orig_start
                if not opening and position == s.masked_end:
                    return s.orig_end
                if s.masked_start < position < s.masked_end:
                    return None
        return None


class Masker:
    """`distinctive_models` are model names that rarely mean anything else in ordinary text."""

    def __init__(self, makes: Iterable[str] = (), distinctive_models: Iterable[str] = ()) -> None:
        self.makes = sorted({*MAKER_NAMES, *makes}, key=lambda n: (-len(n), n))
        self.models = sorted(set(distinctive_models), key=lambda n: (-len(n), n))

    @cached_property
    def _fixed(self) -> list[tuple[str, re.Pattern[str]]]:
        return [(token, re.compile(p, re.IGNORECASE)) for token, p in FIXED_PATTERNS]

    @cached_property
    def _vehicles(self) -> list[tuple[str, re.Pattern[str]]]:
        lists = (("MAKE", self.makes), ("MODEL", self.models))
        return [(token, _names(names)) for token, names in lists if names]

    def mask(self, text: str, make: str | None, models: Iterable[str], year: int | None) -> Masked:
        own = [("MODEL", _names(names)) for names in [_own_models(models)] if names]
        if make:
            own.append(("MAKE", _names([make])))
        spans: list[tuple[int, int, str]] = []
        taken = bytearray(len(text))

        def claim(start: int, end: int, token: str) -> None:
            if start < end and not any(taken[start:end]):
                spans.append((start, end, token))
                taken[start:end] = b"\x01" * (end - start)

        for token, pattern in (*self._fixed, *own, *self._vehicles):
            for match in pattern.finditer(text):
                claim(*match.span(), token)
        if year:
            short = f"{year % 100:02d}"
            for match in re.finditer(rf"['`’]\s?{short}\b", text):
                claim(*match.span(), "YEAR")
            # "05 JEEP": a bare two-digit year only counts right before a vehicle name.
            for start, _, token in list(spans):
                before = re.search(
                    rf"(?<![\d.,/-]){short}(?=\s*$)", text[max(0, start - 6) : start]
                )
                if token in ("MAKE", "MODEL") and before:
                    offset = max(0, start - 6)
                    claim(before.start() + offset, before.end() + offset, "YEAR")
        return _assemble(text, sorted(spans))


PRIVATE_TOKENS = ("EMAIL", "VIN", "PHONE")


def redact(text: str) -> str:
    """Blank out emails, phone numbers and VINs for display, keeping every offset unchanged."""
    for token, pattern in FIXED_PATTERNS:
        if token in PRIVATE_TOKENS:
            text = re.sub(
                pattern, lambda m: re.sub(r"\S", "\u2588", m.group()), text, flags=re.IGNORECASE
            )
    return text


def _names(names: list[str]) -> re.Pattern[str]:
    """Whole names only, any spacing or hyphens, optional plural or possessive."""
    body = "|".join(
        r"[\s-]*".join(re.escape(part) for part in re.split(r"[\s-]+", n))
        for n in sorted(names, key=lambda n: (-len(n), n))
    )
    return re.compile(rf"(?<![A-Z])(?:{body})(?:'?S)?(?![A-Z0-9])", re.IGNORECASE)


def _own_models(models: Iterable[str]) -> list[str]:
    """The record's own model names plus their longer words, e.g. CHEROKEE from GRAND CHEROKEE."""
    names: set[str] = set()
    for model in models:
        clean = " ".join(model.upper().split())
        names |= {n for n in (clean, *re.split(r"[\s-]+", clean)) if len(n) >= 2}
    return sorted(names, key=lambda n: (-len(n), n))


def _assemble(text: str, spans: list[tuple[int, int, str]]) -> Masked:
    segments: list[Segment] = []
    parts: list[str] = []
    at = masked_at = 0

    def add(kind: str, start: int, end: int, piece: str) -> None:
        nonlocal at, masked_at
        segments.append(Segment(kind, start, end, masked_at, masked_at + len(piece)))
        parts.append(piece)
        masked_at += len(piece)
        at = end

    for start, end, token in spans:
        if start > at:
            add("COPY", at, start, text[at:start])
        add("REPLACED", start, end, f"[{token}]")
    if at < len(text):
        add("COPY", at, len(text), text[at:])
    return Masked(text, "".join(parts), tuple(segments))
