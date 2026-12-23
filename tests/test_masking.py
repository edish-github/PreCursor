"""Masking is reversible, hides the vehicle, and never lets a quote be misplaced."""

from __future__ import annotations

import re

import duckdb
import pytest
from hypothesis import given
from hypothesis import strategies as st

from precursor.corpus import by_key, default_masker, mask
from precursor.masking import Masker
from precursor.quotes import Span, locate

MASKER = default_masker()
PIECES = st.sampled_from(
    ["JEEP", "Grand Cherokee", "2005", "'05", "05 ", "05/12/2004", " ", ".", "THE ", "knee",
     "10101116", "14V-438", "[MAKE]", "[", "]", "cherokee's", "É", "\n", "555-123-4567", "a@b.co"]
)  # fmt: skip


@given(st.lists(PIECES | st.text(max_size=5), max_size=30).map("".join))
def test_any_text_can_be_rebuilt(text: str) -> None:
    masked = MASKER.mask(text, "JEEP", ["GRAND CHEROKEE"], 2005)
    assert masked.rebuild() == text
    ends = [(s.orig_end, s.masked_end) for s in masked.segments]
    starts = [(s.orig_start, s.masked_start) for s in masked.segments]
    assert starts == [(0, 0), *ends][: len(starts)]


@given(st.lists(PIECES | st.text(max_size=5), max_size=20).map("".join), st.data())
def test_a_located_quote_is_always_a_substring_of_the_original(
    text: str, data: st.DataObject
) -> None:
    masked = MASKER.mask(text, "JEEP", ["GRAND CHEROKEE"], 2005)
    start = data.draw(st.integers(0, len(masked.text)))
    end = data.draw(st.integers(start, len(masked.text)))
    span = locate(masked.text[start:end], masked)
    if isinstance(span, Span):
        assert text[span.start : span.end] == span.quote


def test_real_complaints_lose_their_identity(ledger: duckdb.DuckDBPyConnection) -> None:
    """AT-11, on every fixture record."""
    keys = [k for (k,) in ledger.execute("SELECT incident_key FROM incident").fetchall()]
    complaints = by_key(ledger, keys)
    assert len(complaints) > 30
    for c in complaints:
        masked = mask(MASKER, c)
        assert masked.rebuild() == c.text
        for name in (c.make, *c.models, str(c.year)):
            assert name is None or not re.search(rf"\b{re.escape(name)}\b", masked.text, re.I), name
        assert c.incident_key.split("|")[0] not in masked.text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("MY 05 JEEP STALLED", "MY [YEAR] [MAKE] STALLED"),
        ("AT 05 MPH THE JEEP STALLED", "AT 05 MPH THE [MAKE] STALLED"),
        ("CALL 555-123-4567 OR A.B@C.COM", "CALL [PHONE] OR [EMAIL]"),
        ("VIN: 1J4GR48K05C000000 STALLED", "[VIN] STALLED"),
        ("VIN NUMBER IS 1J4GR48K05C000000.", "[VIN]."),
        ("RECALL 14V438000 AND 14V-438", "RECALL [CAMPAIGN] AND [CAMPAIGN]"),
        ("ON NOVEMBER 3, 2004 AND 11/03/04", "ON [DATE] AND [DATE]"),
        ("THE GRANDCHEROKEE AND CHEROKEES", "THE [MODEL] AND [MODEL]"),
        ("MILEAGE WAS 2,005", "MILEAGE WAS 2,005"),
        ("SAME AS THE COBALT AND SATURN RECALL", "SAME AS THE [MODEL] AND [MAKE] RECALL"),
        ("THE KEY DID NOT FIT", "THE KEY DID NOT FIT"),
    ],
)
def test_what_is_hidden(text: str, expected: str) -> None:
    assert MASKER.mask(text, "JEEP", ["GRAND CHEROKEE"], 2005).text == expected


def test_quotes_map_back_to_the_owners_words() -> None:
    masked = Masker().mask("THE JEEP  STALLED. KEY HIT. KEY HIT.", "JEEP", [], None)
    span = locate("the [MAKE] stalled", masked)
    assert isinstance(span, Span)
    assert (span.quote, span.contains_mask) == ("THE JEEP  STALLED", True)
    assert locate("MAKE] STALLED", masked) == "QUOTE_SPLITS_MASK"  # AT-14
    assert locate("THE ENGINE DIED", masked) == "QUOTE_NOT_FOUND"
    assert locate("KEY HIT", masked) == "QUOTE_AMBIGUOUS"
    assert locate("  ", masked) == "EMPTY_QUOTE"
