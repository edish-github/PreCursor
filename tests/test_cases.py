"""The calls behind a case: recounting, records, look-alike reports and the landscape.

Complaints and notices are real. Thresholds are lowered as in test_release.py, so the states and
dates mean nothing outside these tests.
"""

from __future__ import annotations

import asyncio
import base64
import gzip
import json
import lzma
import zipfile
import zlib
from datetime import date
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from conftest import FIXTURES
from precursor.adapters.bulletins import Bulletin, check_dictionary, read_period
from precursor.api.app import create_app
from precursor.config import Config
from precursor.reader.screen import system_prompt
from precursor.reader.watched import question
from precursor.records import Records, fold, rank
from precursor.release.bulletins import write_pack
from precursor.release.search import search_folder
from precursor.release.watchlist import load_watchlist
from precursor.words import OPINIONS, alike, named_vehicle, suggest
from test_release import KNEE, api, released, results  # noqa: F401 - fixtures

SORENTO = {("KIA", "SORENTO"): ("KIA", "SORENTO")}
LIGHTS = [["headlight", "headlights", "headlamp", "headlamps"], ["out", "off"], ["night", "dark"]]


@pytest.fixture(scope="module")
def notices(tmp_path_factory: pytest.TempPathFactory) -> list[Bulletin]:
    path = tmp_path_factory.mktemp("b") / "b.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("data.txt", gzip.decompress((FIXTURES / "bulletins.tsv.gz").read_bytes()))
    return read_period(path, ["KIA"], (2015, 2027))


@pytest.fixture(scope="module")
def records(released: Config, notices: list[Bulletin], tmp_path_factory: pytest.TempPathFactory):  # type: ignore[no-untyped-def]  # noqa: F811
    folder = tmp_path_factory.mktemp("pack")
    (folder / "official.sqlite").symlink_to(search_folder(released) / "official.sqlite")
    write_pack(folder / "bulletins.sqlite", notices, SORENTO)
    return Records(folder)


def test_a_notice_is_one_entry_however_many_rows_it_has(notices: list[Bulletin]) -> None:
    body = gzip.decompress((FIXTURES / "bulletins.tsv.gz").read_bytes())
    rows = [line.split(b"\t") for line in body.splitlines()]
    assert len(notices) == len({r[0] for r in rows}) < len(rows)
    first = min(n.public_on for n in notices if n.document.startswith("WTY031"))
    assert first == date(2023, 5, 4)
    assert all(
        make == "KIA" and 2016 <= year <= 2018 for n in notices for make, _, year in n.covers
    )


def test_a_changed_bulletin_layout_is_refused() -> None:
    assert (check_dictionary('1 "Something Else" CHAR(9)') or "").startswith("SCHEMA_MISMATCH")


def test_records_using_the_searched_words_come_first(records: Records) -> None:
    items = records.of_vehicle("KIA", "SORENTO", 2016, 2018)
    listed = fold(rank(items, LIGHTS, [0.01, 0.3, 0.05]))
    assert {i["number"][:6] for i in listed[:2]} == {"WTY031", "SC330_"}
    assert all("head" in i["text"].lower() for i in listed[:2])
    assert not listed[-1]["relevant"]
    assert len({i["campaign"] for i in listed}) == len(listed) == 3
    assert sum(i["copies"] for i in listed) == len(items)
    assert all(i["day"] <= i["last_day"] for i in listed)


def test_a_word_everyone_uses_does_not_make_a_record_relevant(records: Records) -> None:
    items = records.of_vehicle("KIA", "SORENTO", 2016, 2018)
    listed = rank(items, LIGHTS, [0.01, 0.3, 0.05])
    for item in listed:
        assert item["relevant"] == bool({0, 2} & set(item["matched_groups"]))


def case(api: TestClient, **changes: object) -> dict[str, object]:  # noqa: F811
    where = {"make": "JEEP", "family": "GRAND CHEROKEE", "first_year": 2005, "last_year": 2005}
    reply = api.get("/api/v1/word-tests/case", params=KNEE | where | changes)
    assert reply.status_code == 200, reply.text
    found: dict[str, object] = reply.json()
    return found


def test_a_case_counts_what_the_search_counts(api: TestClient) -> None:  # noqa: F811
    listed = api.get("/api/v1/word-tests", params=KNEE).json()["vehicles"]
    assert listed
    for v in listed:
        where = {k: v[k] for k in ("make", "family", "first_year", "last_year")}
        found = case(api, **where)
        assert {k: found[k] for k in v if k != "place"} == {
            k: x for k, x in v.items() if k != "place"
        }
        assert found["line"][-1] == v["reports"]  # type: ignore[index]
        assert found["usual"][-1] == pytest.approx(v["expected"], abs=0.01)  # type: ignore[index]


def behind(api: TestClient, v: dict[str, object]) -> list[str]:  # noqa: F811
    where = {k: v[k] for k in ("make", "family", "first_year", "last_year")}
    reply = api.get("/api/v1/word-tests/complaints", params=KNEE | where | {"limit": 50})
    return [i["odino"] for i in reply.json()["items"]]


def test_reports_can_only_be_taken_out_of_the_case_itself(api: TestClient) -> None:  # noqa: F811
    vehicles = api.get("/api/v1/word-tests", params=KNEE).json()["vehicles"]
    for v in vehicles:
        where = {k: v[k] for k in ("make", "family", "first_year", "last_year")}
        before = case(api, **where)
        mine = behind(api, v)
        for n in range(1, len(mine) + 1):
            after = case(api, **where, without=",".join(mine[:n]))
            assert (after["removed"], after["reports"]) == (n, v["reports"] - n)
            assert after["log10_e"] <= before["log10_e"]  # type: ignore[operator]
        # Removing another vehicle's reports would lower the average and strengthen this case.
        other = next(o for o in vehicles if o["family"] != v["family"])
        assert case(api, **where, without=",".join(behind(api, other))) == before


def test_a_past_view_of_a_case_ignores_everything_later(api: TestClient) -> None:  # noqa: F811
    whole = case(api)
    for month in ("2005-06", "2007-01"):
        past = case(api, as_of=month)
        months = past["months"]
        assert months[-1] == month  # type: ignore[index]
        n = len(months)  # type: ignore[arg-type]
        assert past.get("line") in (None, whole["line"][:n])  # type: ignore[index]
        for state in ("corrected_month", "alone_month"):
            seen = whole[state] if whole[state] and str(whole[state]) <= month else None
            assert past.get(state) == seen


def test_a_month_before_the_first_complaint_is_refused(api: TestClient) -> None:  # noqa: F811
    where = {"make": "JEEP", "family": "GRAND CHEROKEE", "first_year": 2005, "last_year": 2005}
    params = KNEE | where | {"as_of": "1990-01"}
    assert api.get("/api/v1/word-tests/case", params=params).status_code == 422


def test_only_reports_from_the_chosen_years_count_as_removed(api: TestClient) -> None:  # noqa: F811
    mine = api.get(
        "/api/v1/word-tests/complaints",
        params=KNEE | {"make": "JEEP", "family": "GRAND CHEROKEE", "limit": 100,
                       "first_year": 2003, "last_year": 2011},
    ).json()["items"]  # fmt: skip
    in_2005 = sum(i["model_year"] == 2005 for i in mine)
    assert 0 < in_2005 < len(mine)
    assert case(api, without=",".join(i["odino"] for i in mine))["removed"] == in_2005


def test_every_vehicle_that_stands_out_is_listed(api: TestClient) -> None:  # noqa: F811
    found = api.get("/api/v1/word-tests", params=KNEE).json()
    listed = [v for v in found["vehicles"] if v["state"] == "FLAGGED"]
    assert len(listed) == found["flagged"]


def test_too_few_complaints_is_an_answer(api: TestClient) -> None:  # noqa: F811
    assert case(api, first_year=2011, last_year=2011)["status"] == "TOO_FEW_COMPLAINTS"


def test_the_landscape_holds_every_complaint_once(api: TestClient) -> None:  # noqa: F811
    ground = api.get("/api/v1/word-tests/ground", params={"window": "past"}).json()
    packed = zlib.decompress(base64.b64decode(ground["counts"]))
    counts = np.frombuffer(packed, "<u2").reshape(len(ground["vehicles"]), ground["months"])
    assert counts.sum() == ground["complaints"]
    found = api.get("/api/v1/word-tests", params=KNEE).json()
    assert sum(n for _, _, n in found["rise"]) == found["matched"]
    assert all(n <= counts[v, m] for v, m, n in found["rise"])
    for v in found["vehicles"]:
        assert ground["vehicles"][v["place"]] == [v["make"], v["family"]]


def test_repeated_reports_are_paired_but_not_merged() -> None:
    body = gzip.decompress((FIXTURES / "cmpl.tsv.gz").read_bytes()).decode("latin-1")
    rows = [line.split("\t") for line in body.splitlines() if line.strip()]
    texts: dict[int, str] = {}
    for r in rows:
        texts[int(r[1])] = r[19]
    pairs = {(p["first"], p["second"]): p["why"] for p in alike(texts)}
    # Two owners' reports with the same wording, filed a number apart.
    assert pairs[("10128091", "10128093")] == "SAME_WORDS"
    assert ("10101116", "10480814") not in pairs
    assert all(a < b for a, b in pairs)


def test_the_replay_landscape_holds_only_confirmed_reports(api: TestClient) -> None:  # noqa: F811
    ground = api.get("/api/v1/word-tests/ground", params={"window": "past"}).json()
    replay = api.get("/api/v1/word-tests/ground/key-contact-shutoff").json()
    assert len(replay["months"]) == ground["months"]
    raised: dict[int, int] = {}
    for place, _, n in replay["rise"]:
        raised[place] = raised.get(place, 0) + n
    assert replay["vehicles"]
    for v in replay["vehicles"]:
        assert ground["vehicles"][v["place"]] == [v["make"], v["family"]]
        listed = api.get(f"/api/v1/signals/{v['id']}/reports").json()["total"]
        assert raised[v["place"]] == listed
    assert api.get("/api/v1/word-tests/ground/nothing").status_code == 404


def test_the_example_shows_what_the_ai_was_sent(api: TestClient) -> None:  # noqa: F811
    example = api.get("/api/v1/trust", params={"mechanism": "key-contact-shutoff"}).json()[
        "example"
    ]
    complaint = api.get(f"/api/v1/complaints/{example['key']}").json()
    assert "[MAKE]" in example["sent"]
    assert complaint["make"].lower() not in example["sent"].lower()


def test_naming_a_car_points_at_it_and_never_searches_for_its_name() -> None:
    listed = {"makes": {"chevy": "CHEVROLET"}, "models": ["SORENTO"], "ignored": [], "groups": [],
              "joined": ["seat belt"]}  # fmt: skip
    families = [("KIA", "SORENTO"), ("FORD", "EDGE"), ("FORD", "F-150"), ("CHEVROLET", "BOLT EV"),
                ("CHEVROLET", "BOLT EUV"), ("HONDA", "CR-V")]  # fmt: skip

    def ask(text: str) -> tuple[str, object]:
        rest, named = named_vehicle(listed, families, text)
        return " ".join(rest.split()).lower(), named and (named["make"], named["family"])

    assert ask("my 2017 Ford Edge leaks coolant") == ("my leaks coolant", ("FORD", "EDGE"))
    assert ask("ford f-150 stalls") == ("stalls", ("FORD", "F-150"))
    for spelled in ("ford f150 stalls", "F 150 Ford stalls"):
        assert ask(spelled) == ("stalls", ("FORD", "F-150"))
    assert ask("honda crv") == ("", ("HONDA", "CR-V"))
    assert ask("Chevy stalls") == ("stalls", ("CHEVROLET", None))
    assert ask("chevy bolt catches fire") == ("catches fire", ("CHEVROLET", None))
    assert ask("sorento headlights go out") == ("headlights go out", ("KIA", "SORENTO"))
    # The most complained about first. Small makes are called Escape and Cruiser too.
    families[:] = [("FORD", "ESCAPE"), ("RAM", "1500"), ("DODGE", "DURANGO"),
                   ("TOYOTA", "LAND CRUISER"), ("ESCAPE", "TRAILER"), ("CRUISER", "RV"),
                   ("KIA", "SORENTO"), ("FORD", "EDGE")]  # fmt: skip
    assert ask("ford escape engine fire") == ("engine fire", ("FORD", "ESCAPE"))
    assert ask("toyota land cruiser brakes") == ("brakes", ("TOYOTA", "LAND CRUISER"))
    assert ask("dodge ram 1500 shakes") == ("shakes", ("RAM", "1500"))
    assert ask("ford fire") == ("fire", ("FORD", None))
    # Without a make, an ordinary word stays a word.
    assert ask("seat has a sharp edge") == ("seat has a sharp edge", None)
    left = named_vehicle(listed, families, "Ford seat belt won't latch, didn’t")[0]
    assert suggest(listed, left)["groups"] == [["seatbelt"], ["latch"]]


def test_a_visitor_leaving_early_is_not_an_error(api: TestClient) -> None:  # noqa: F811
    """Typing quickly cancels requests. Each one used to fill the log with a crash."""
    app: Any = api.app
    sent: list[Any] = []

    async def gone() -> dict[str, Any]:
        return {"type": "http.disconnect"}

    async def send(message: Any) -> None:
        sent.append(message)

    scope = {
        "type": "http", "method": "GET", "path": "/api/v1/health", "raw_path": b"/api/v1/health",
        "query_string": b"", "headers": [], "scheme": "http", "server": ("test", 80),
        "client": ("test", 1), "root_path": "", "http_version": "1.1",
    }  # fmt: skip
    asyncio.run(app(scope, gone, send))
    headers = dict(sent[0]["headers"])
    assert headers[b"cache-control"] == b"public, max-age=300, s-maxage=31536000"
    assert headers[b"x-content-type-options"] == b"nosniff"
    assert b"default-src 'none'" in headers[b"content-security-policy"]


def test_the_ai_opinion_is_offered_only_when_it_read_most_reports(
    api: TestClient,  # noqa: F811
    released: Config,  # noqa: F811
) -> None:
    params = KNEE | {
        "make": "JEEP", "family": "GRAND CHEROKEE", "first_year": 2004,
        "last_year": 2006, "window": "past",
    }  # fmt: skip
    assert api.get("/api/v1/word-tests/opinions", params=params).json()["items"] == {}
    listed = api.get("/api/v1/word-tests/complaints", params=params | {"limit": 100}).json()
    numbers = [r["odino"] for r in listed["items"]]

    def offered(read: list[str]) -> dict[str, Any]:
        # The opinion itself is a stand-in. Only when it is shown is being tested.
        stored = {"model": "stand-in", "read": {"q": {n: ["unclear", ""] for n in read}}}
        path = search_folder(released) / OPINIONS
        before = path.read_bytes()
        path.write_bytes(lzma.compress(json.dumps(stored).encode()))
        try:
            fresh = TestClient(create_app(released.data / "release" / "results.sqlite"))
            found: dict[str, Any] = fresh.get("/api/v1/word-tests/opinions", params=params).json()
        finally:
            path.write_bytes(before)
        return found["items"]

    assert set(offered(numbers)) == set(numbers)
    assert offered(numbers[: (len(numbers) - 1) // 2]) == {}


def test_a_question_built_from_a_pattern_says_what_does_not_count() -> None:
    pattern = next(p for p in load_watchlist().patterns if p.id == "seatbelt-fails")
    prompt = system_prompt(question(pattern))
    assert "Seat belt will not latch or releases." in prompt
    assert "Only a recall notice" in prompt
    assert "{" not in prompt


def test_the_reading_example_marks_the_quote_in_the_owners_words(
    released: Config,  # noqa: F811
) -> None:
    # The start of a real report, NHTSA complaint 11644167. The counts beside it are stand-ins.
    text = (
        "The contact owns a 2022 Hyundai Palisade. The contact stated that the driver's side and "
        "passenger’s side front seat belts unlatched unintendedly."
    )
    quote = "unlatched unintendedly"
    example = {"odino": "11644167", "sent": text, "text": text, "quote": quote}
    stored = {"model": "stand-in", "read": {}, "quotes": 0, "rejected": 0, "example": example}
    path = search_folder(released) / OPINIONS
    before = path.read_bytes()
    path.write_bytes(lzma.compress(json.dumps(stored).encode()))
    try:
        fresh = TestClient(create_app(released.data / "release" / "results.sqlite"))
        found = fresh.get("/api/v1/word-tests/reader").json()["example"]
    finally:
        path.write_bytes(before)
    assert "".join(s["text"] for s in found["segments"]) == text
    assert [s["text"] for s in found["segments"] if s["marks"]] == [quote]
    assert set(found) == {"odino", "sent", "segments"}
