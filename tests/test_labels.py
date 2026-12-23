"""Scoring against people, checked by hand. The rows here are arithmetic, not complaints."""

from __future__ import annotations

from pathlib import Path

import pytest

from precursor.labels import Drawn, _rates, _safe, accuracy, agreement, read_answers

ROWS = [Drawn(1, "a", "LIKELY", 2), Drawn(2, "b", "LIKELY", 2), Drawn(3, "c", "RANDOM", 100)]


def test_each_row_counts_for_the_complaints_it_stands_for() -> None:
    truth = {1: True, 2: False, 3: True}
    said = {1: True, 2: True, 3: False}
    # Right: 2 of 4 claimed. Found: 2 of 102 real, because the missed row stands for 100.
    assert _rates(ROWS, truth, said) == (0.5, pytest.approx(2 / 102))
    result = accuracy(ROWS, truth, said, seed=1)
    assert result["precision"]["low"] <= 0.5 <= result["precision"]["high"]


def test_nothing_claimed_is_unknown_not_perfect() -> None:
    nothing = dict.fromkeys((1, 2, 3), False)
    assert _rates(ROWS, nothing, nothing) == (None, None)


def test_agreement_by_hand() -> None:
    a = {1: True, 2: True, 3: False, 4: False}
    b = {1: True, 2: False, 3: False, 4: False}
    # 3 of 4 the same; chance = 0.5*0.25 + 0.5*0.75 = 0.5; kappa = 0.25/0.5.
    assert agreement(a, b) == {"rows": 4, "same": 0.75, "kappa": 0.5}


def test_answers_are_read_strictly(tmp_path: Path) -> None:
    sheet = tmp_path / "s.csv"
    sheet.write_text("number,answer,complaint\n1,Yes,x\n2, no ,x\n3,unsure,x\n4,,x\n")
    assert read_answers(sheet) == {1: True, 2: False, 3: None}
    sheet.write_text("number,answer,complaint\n1,maybe,x\n")
    with pytest.raises(ValueError, match="maybe"):
        read_answers(sheet)


def test_complaint_text_cannot_run_as_a_formula() -> None:
    assert _safe("=HYPERLINK(1)").startswith("'")
    assert _safe("THE CAR") == "THE CAR"
