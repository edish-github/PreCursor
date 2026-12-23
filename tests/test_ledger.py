"""Ledger rules, checked on real NHTSA records."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import duckdb
import pytest
from pydantic import ValidationError

from conftest import register
from precursor.adapters.nhtsa import SOURCES, SnapshotRegistry, check_dictionary
from precursor.config import Config, load_config
from precursor.identity import load_aliases, model_family
from precursor.ledger.build import build_ledger
from precursor.ledger.visibility import update_dates


def one(con: duckdb.DuckDBPyConnection, sql: str, *args: object) -> tuple[object, ...]:
    row = con.execute(sql, list(args)).fetchone()
    assert row is not None
    return row


def visible(con: duckdb.DuckDBPyConnection, odino: str) -> tuple[object, ...]:
    return one(con, "SELECT visible_from, visibility_basis FROM incident WHERE odino = ?", odino)


def test_one_complaint_counts_once_however_many_component_rows(
    ledger: duckdb.DuckDBPyConnection,
) -> None:
    """AT-3."""
    rows, components = one(
        ledger, "SELECT row_count, components FROM incident WHERE odino = '10480814'"
    )
    assert rows == 3
    assert components == ["ELECTRICAL SYSTEM", "ENGINE", "SERVICE BRAKES"]
    assert one(ledger, "SELECT count(*) FROM incident WHERE odino = '10480814'") == (1,)


def test_changed_cmplid_is_not_a_new_record(tmp_path: Path) -> None:
    """AT-4. CMPLID is renumbered; the incidents must stay exactly the same."""

    def renumber(name: str, body: bytes) -> bytes:
        if name != "cmpl":
            return body
        lines = body.split(b"\r\n")
        return b"\r\n".join(
            b"9%d" % i + x[x.index(b"\t") :] if x else x for i, x in enumerate(lines)
        )

    digests = []
    for folder, edit in (("a", lambda _, b: b), ("b", renumber)):
        config = load_config().model_copy(update={"data_dir": tmp_path / folder})
        register(config, edit)
        digests.append(build_ledger(config)["digest"])
    assert digests[0]["cmpl_row"] != digests[1]["cmpl_row"]
    assert digests[0]["incident"] == digests[1]["incident"]
    assert digests[0]["narrative"] == digests[1]["narrative"]


def test_one_number_can_cover_two_vehicles_before_the_2002_change(
    ledger: duckdb.DuckDBPyConnection,
) -> None:
    makes = ledger.execute(
        "SELECT make FROM incident WHERE odino = '6900627' ORDER BY make"
    ).fetchall()
    assert makes == [("DODGE",), ("FORD",)]


@pytest.mark.parametrize(
    ("odino", "expected"),
    [
        ("10101116", (date(2004, 11, 16), "ADDED")),
        ("10277637", (date(2010, 8, 19), "UPDATE_MARKER")),  # added 2009-07-21, extended later
        ("10074060", (date(2004, 6, 22), "RECEIVED")),  # added a month before it was received
        ("10545302", (None, "UNDATABLE_UPDATE")),  # marker says 2103
    ],
)
def test_visible_date(
    ledger: duckdb.DuckDBPyConnection, odino: str, expected: tuple[object, ...]
) -> None:
    assert visible(ledger, odino) == expected


def test_records_without_an_added_date_stay_out_of_past_views(tmp_path: Path) -> None:
    """AT-13."""
    column = SOURCES[0].fields.index("datea")

    def drop_added_date(name: str, body: bytes) -> bytes:
        if name != "cmpl":
            return body
        rows = [line.split(b"\t") for line in body.split(b"\r\n") if line]
        return b"\r\n".join(
            b"\t".join(b"" if i == column else c for i, c in enumerate(r)) for r in rows
        )

    config = load_config().model_copy(update={"data_dir": tmp_path})
    register(config, drop_added_date)
    build_ledger(config)
    with duckdb.connect(str(config.ledger_path), read_only=True) as con:
        assert one(con, "SELECT count(visible_from) FROM incident") == (0,)
        assert visible(con, "10101116") == (None, "NO_ADDED_DATE")


def test_bad_dates_become_null_with_a_record(ledger: duckdb.DuckDBPyConnection) -> None:
    assert one(ledger, "SELECT faildate FROM incident WHERE odino = '10074380'") == (None,)
    assert one(
        ledger,
        "SELECT field, raw_value, issue FROM data_quality WHERE record = '10074380'",
    ) == ("cmpl.faildate", "19010101", "OUT_OF_RANGE")


def test_blank_lines_are_logged_not_dropped(ledger: duckdb.DuckDBPyConnection) -> None:
    assert ledger.execute(
        "SELECT source, issue, count(*) FROM source_problem GROUP BY ALL"
    ).fetchall() == [("rcl_pre_2010", "BLANK_LINE", 5)]


def test_rebuilding_changes_nothing(fixture_config: Config) -> None:
    assert build_ledger(fixture_config)["digest"] == build_ledger(fixture_config)["digest"]


def test_stored_text_is_unchanged_and_hashed(ledger: duckdb.DuckDBPyConnection) -> None:
    text, matches = one(
        ledger,
        "SELECT text, sha256(text) = text_sha256 FROM narrative WHERE incident_key = '10480814'",
    )
    assert matches
    assert "MY KNEE DID NOT HIT THE KEYS" in str(text).upper()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("UPDATED 12/30/10", [date(2010, 12, 30)]),  # must not be read as the year 10
        ("UPDATED 11/24/2014", [date(2014, 11, 24)]),
        ("UPDATED 03/05/10  UPDATED 05/10/10", [date(2010, 3, 5), date(2010, 5, 10)]),
        ("UPDATED, TSB 04-02-35", []),
        ("UPDATE PER TSB21-09-00", []),
        ("UPDATED 13/45/10", [None]),
    ],
)
def test_update_markers(text: str, expected: list[date | None]) -> None:
    assert [day for _, day in update_dates(text)] == expected


@pytest.mark.parametrize(
    ("make", "model", "expected"),
    [
        ("JEEP", "COMMANDER 4X2", ("COMMANDER", "SUFFIX")),
        ("CHEVROLET", "COBALT SS", ("COBALT", "ALIAS")),
        ("JEEP", "GRAND CHEROKEE", ("GRAND CHEROKEE", "EXACT")),
        ("FORD", "UNKNOWN", (None, "UNRESOLVED")),
    ],
)
def test_model_family(make: str, model: str, expected: tuple[str | None, str]) -> None:
    assert model_family(load_aliases(), make, model) == expected


def test_changed_dictionary_quarantines_the_file() -> None:
    source = SOURCES[1]
    lines = [f"{i} {name.upper()} CHAR(10)" for i, name in enumerate(source.fields, start=1)]
    assert check_dictionary(source, "\n".join(lines)) is None
    assert "SCHEMA_MISMATCH" in str(check_dictionary(source, "\n".join([*lines, "12 NEW CHAR(1)"])))


def test_a_quarantined_file_does_not_replace_the_last_good_one(fixture_config: Config) -> None:
    registry = SnapshotRegistry(fixture_config)
    good = registry.latest_ok("cmpl")
    registry.add(type(good)(**{**good.__dict__, "sha256": "0" * 64, "status": "QUARANTINED"}))
    assert registry.latest_ok("cmpl") == good


def test_unknown_setting_stops_the_run(tmp_path: Path) -> None:
    from precursor.config import ROOT

    text = (ROOT / "config" / "precursor.yaml").read_text()
    path = tmp_path / "c.yaml"
    path.write_text(text.replace("alpha:", "alhpa:"))
    with pytest.raises(ValidationError):
        load_config(path)


def test_repeated_setting_stops_the_run(tmp_path: Path) -> None:
    from precursor.config import ROOT

    text = (ROOT / "config" / "precursor.yaml").read_text()
    path = tmp_path / "c.yaml"
    path.write_text(text + "\nseed: 1\n")
    with pytest.raises(ValueError, match="repeated settings"):
        load_config(path)
