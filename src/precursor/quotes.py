"""Turn a quote returned by a model into exact character offsets in the owner's own text."""

from __future__ import annotations

import re
from dataclasses import dataclass

from precursor.masking import Masked

MIN_WORDS_IF_REPEATED = 4


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    quote: str
    contains_mask: bool


def locate(quote: str, masked: Masked) -> Span | str:
    """A Span whose quote is a substring of the original, or a rejection code.

    Models tidy spacing and capitals, so those differences are allowed when searching. The
    stored quote is always cut from the original text, never taken from the model.
    """
    words = quote.split()
    if not words:
        return "EMPTY_QUOTE"
    pattern = re.compile(r"\s+".join(re.escape(w) for w in words), re.IGNORECASE)
    found = list(pattern.finditer(masked.text))
    if not found:
        return "QUOTE_NOT_FOUND"
    if len(found) > 1 and len(words) < MIN_WORDS_IF_REPEATED:
        return "QUOTE_AMBIGUOUS"
    start, end = found[0].span()
    mapped = masked.to_original(start, end)
    if mapped is None:
        return "QUOTE_SPLITS_MASK"
    replaced = any(
        s.kind == "REPLACED" and s.masked_start < end and s.masked_end > start
        for s in masked.segments
    )
    return Span(*mapped, masked.original[mapped[0] : mapped[1]], replaced)
