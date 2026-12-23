"""Cut a complaint into marked pieces, so the interface never has to work with offsets."""

from __future__ import annotations

from itertools import pairwise
from typing import Any


def segments(text: str, spans: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pieces that join back into the exact text, each listing the marks that cover it."""
    edges = sorted({0, len(text), *(s["start"] for s in spans), *(s["stop"] for s in spans)})
    pieces = []
    for start, stop in pairwise(edges):
        covering = [i for i, s in enumerate(spans) if s["start"] <= start and s["stop"] >= stop]
        pieces.append({"text": text[start:stop], "marks": covering})
    return pieces
