"""From checked answers to the results file, the dossier and the API.

The complaints, recalls and quotes are real. The model answers are written here, and the
statistical thresholds are lowered so that 33 complaints can reach every branch. The dates this
produces mean nothing outside these tests.
"""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
from collections.abc import Iterator
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pytest
from fastapi.testclient import TestClient

from conftest import FIXTURES, register
from precursor.api.app import create_app
from precursor.api.evidence import segments
from precursor.api.store import Store
from precursor.api.words import mark
from precursor.bench import _compare, _months_ahead
from precursor.chains import explained_links, for_vehicle, load_join, reported_links, reports_both
from precursor.config import Config
from precursor.context import PublicEvent, compare_with_peers, known_events, measure_publicity
from precursor.corpus import STUDY, by_key, connect, default_masker, mask, matching, scope_params
from precursor.dossier import SignalFacts, statements
from precursor.filings import load_filing
from precursor.labels import Drawn, folder, score
from precursor.ledger.build import build_ledger
from precursor.masking import redact
from precursor.quotes import Span
from precursor.reader import screen
from precursor.reader.client import ArtifactStore, Reply, Request, artifact_store
from precursor.reader.detail import Detail, Mark
from precursor.reader.run import Stage, _write, load_readings, readings_path
from precursor.release.build import build_release
from precursor.release.lookahead import Pairs, compare
from precursor.release.search import build_search, search_folder
from precursor.release.trust import exact_interval
from precursor.release.watchlist import build_watchlist, load_watchlist
from precursor.signatures import load_mechanisms
from precursor.stats.panel import Cohort
from precursor.stats.placebo import placebo_words
from precursor.stats.recheck import recheck
from precursor.stats.run import run_stats, stats_path
from precursor.verify import content_digest
from precursor.words import as_query

MECHANISM = load_mechanisms()["key-contact-shutoff"]
JEEP = "key-contact-shutoff--jeep-grand-cherokee"
# failure words, condition words
QUOTES = {
    "10101116": ("THIS CAUSED THE VEHICLE TO SHUT OFF", "KNEE WOULD HIT THE IGNITION SWITCH"),
    "10103300": ("THIS CAUSED THE VEHICLE TO SHUT DOWN", "KNEES HIT AGAINST THE IGNITION"),
    "10116788": ("CAR TURNED OFF", "HIS KNEE BUMPED THE KEY"),
    "10128091": ("THE IGNITION CAN BE TURNED OFF WHILE IN GEAR", "WITH A BRUSH OF THE KNEE"),
    "10128093": ("THE IGNITION CAN BE TURNED OFF WHILE IN GEAR", "WITH A BRUSH OF THE KNEE"),
    "10131310": ("THE ENGINE TURNING OFF", "KNEE HITS THE IGNITION"),
    "10134151": ("THE ENGINE DIED", "BUMPED THE KNEE UNDER THE STEERING COLUMN"),
    "10145959": ("ENOUGH TO TURN THE CAR OFF", "BRUSHING THE KEY CHAIN WITH MY LEG"),
}
NOT_REPORTED = ("10480814", "10299188", "10197022")


def write_answers(config: Config) -> None:
    """Pass hand-written answers through the real checks, then store them as two readers."""
    store: ArtifactStore = artifact_store(config)
    masker = default_masker()
    with connect(config) as con:
        complaints = by_key(con, [*QUOTES, *NOT_REPORTED])
    batch = [screen.Item(c, mask(masker, c)) for c in complaints]
    answers = []
    for n, item in enumerate(batch, 1):
        failure, condition = QUOTES.get(item.complaint.incident_key, ("", ""))
        verdict = "yes" if failure else "no"
        answers.append(
            {"n": n, "verdict": verdict, "denied": item.complaint.incident_key == "10480814",
             "failure_quote": failure, "condition_quote": condition}
        )  # fmt: skip
    for stage, model in ((Stage.SCREEN, "gemini-first"), (Stage.SECOND, "gemini-second")):
        text = json.dumps({"answers": answers})
        request = Request(model, "test", "s", "u", {}, 10)
        raw = {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}]}
        store.put(request, raw, 0.1)
        readings, missing = screen.check(
            Reply(request.id, model, None, text, "STOP", 0, 0), batch, MECHANISM
        )
        assert not missing
        wanted = readings if stage is Stage.SCREEN else [r for r in readings if r.verdict == "yes"]
        _write(readings_path(config, MECHANISM, stage), wanted)


def label(config: Config) -> None:
    """The same hand-written answers as labels, with the owner's denial left unsettled."""
    target = folder(config, MECHANISM)
    target.mkdir(parents=True)
    keys = sorted(load_readings(config, MECHANISM, Stage.SCREEN))
    drawn = [Drawn(n, k, "LIKELY", 1.0) for n, k in enumerate(keys, 1)]
    (target / "drawn.json").write_text(json.dumps([d.__dict__ for d in drawn]))
    answer = {**dict.fromkeys(QUOTES, "yes"), **dict.fromkeys(NOT_REPORTED, "no")}
    answer["10480814"] = "unsure"
    lines = [f"{d.number},{answer[d.key.split('|')[0]]},\n" for d in drawn]
    (target / "answers.csv").write_text("number,answer,reason\n" + "".join(lines))
    (target / "answers.json").write_text(json.dumps({"labelled_by": "The test's author"}))


@pytest.fixture(scope="module")
def released(tmp_path_factory: pytest.TempPathFactory) -> Config:
    from precursor.config import load_config

    config = load_config()
    lowered = config.statistics.model_copy(
        update={"cohort_min_complaints": 2, "alpha": 0.9, "fdr_q": 0.999}
    )
    config = config.model_copy(
        update={"data_dir": tmp_path_factory.mktemp("release"), "statistics": lowered}
    )
    register(config)
    build_ledger(config)
    write_answers(config)
    run_stats(config, MECHANISM)
    label(config)
    build_release(config, [MECHANISM])
    build_search(config)
    return config


@pytest.fixture(scope="module")
def results(released: Config) -> Path:
    return released.data / "release" / "results.sqlite"


@pytest.fixture(scope="module")
def api(results: Path, tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestClient]:
    with TestClient(create_app(results, tmp_path_factory.mktemp("d") / "decisions.sqlite")) as c:
        yield c


def get(api: TestClient, path: str, status: int = 200) -> dict[str, object]:
    response = api.get(f"/api/v1{path}")
    assert response.status_code == status, response.text
    found: dict[str, object] = response.json()
    return found


# The results file ---------------------------------------------------------------------------


def test_the_hosted_copy_opens_from_its_compressed_file(results: Path, tmp_path: Path) -> None:
    packed = results.with_name(results.name + ".xz")
    (tmp_path / packed.name).write_bytes(packed.read_bytes())
    assert Store(tmp_path / results.name).meta("built_at") == Store(results).meta("built_at")


def test_every_stored_quote_is_the_owners_exact_words(results: Path) -> None:
    con = sqlite3.connect(results)
    rows = con.execute(
        "SELECT text, start, stop, quote FROM span JOIN complaint ON key = complaint_key"
    ).fetchall()
    assert len(rows) == 2 * len(QUOTES)
    for text, start, stop, quote in rows:
        assert text[start:stop] == quote


def test_only_agreed_complaints_count(results: Path) -> None:
    con = sqlite3.connect(results)
    counted = {k for (k,) in con.execute(
        "SELECT complaint_key FROM decision WHERE outcome = 'COUNTED'")}  # fmt: skip
    assert counted == set(QUOTES)


def test_no_private_details_are_published(results: Path) -> None:
    con = sqlite3.connect(results)
    for table, column in (("complaint", "text"), ("document", "remedy"), ("document", "defect")):
        for (text,) in con.execute(f"SELECT {column} FROM {table}"):
            assert redact(text) == text


def test_building_twice_gives_the_same_content(released: Config, results: Path) -> None:
    before = content_digest(results)
    build_release(released, [MECHANISM])
    assert content_digest(results) == before


def test_a_changed_result_is_noticed(results: Path, tmp_path: Path) -> None:
    copy = tmp_path / "copy.sqlite"
    copy.write_bytes(results.read_bytes())
    with sqlite3.connect(copy) as con:
        con.execute("UPDATE signal SET reports = reports + 1 WHERE id = ?", [JEEP])
    assert content_digest(copy) != content_digest(results)


def test_a_second_method_gives_the_same_dates(released: Config) -> None:
    with connect(released) as con:
        ours = recheck(con, scope_params(MECHANISM), sorted(QUOTES), released.statistics)
    with duckdb.connect(str(stats_path(released, MECHANISM)), read_only=True) as stats:
        stored = stats.execute(
            """SELECT make, family, first_year, last_year, alone_month, corrected_month,
              peak_log10_e FROM hypothesis WHERE source_kind = 'MECHANISM' AND reports > 0"""
        ).fetchall()
    assert any(row[5] for row in stored)
    for *cohort, alone, corrected, peak in stored:
        dates = ours[tuple(cohort)]  # type: ignore[index]
        assert (dates.alone, dates.corrected) == (alone, corrected)
        assert dates.peak_log10_e == pytest.approx(peak, abs=1e-9)


# The evidence gate (AT-7) -------------------------------------------------------------------


def test_thin_evidence_abstains_with_reasons(api: TestClient) -> None:
    items = {i["id"]: i for i in get(api, "/signals")["items"]}  # type: ignore[attr-defined]
    cobalt = items["key-contact-shutoff--chevrolet-cobalt"]
    assert cobalt["reports"] == 2
    assert cobalt["state"] == "ABSTAINED"
    assert "LOW_SUPPORT" in cobalt["codes"]
    assert items[JEEP]["state"] == "FLAGGED"
    assert items[JEEP]["position"] == 1


# The dossier --------------------------------------------------------------------------------


def test_every_dossier_sentence_points_at_something_stored(api: TestClient, results: Path) -> None:
    con = sqlite3.connect(results)
    complaints = {k for (k,) in con.execute("SELECT key FROM complaint")}
    recalls = {k for (k,) in con.execute("SELECT number FROM document")}
    cohorts = {k for (k,) in con.execute("SELECT cohort_id FROM cohort")}
    labels = {k for (k,) in con.execute("SELECT label FROM baseline")}
    cases = {k for (k,) in con.execute("SELECT number FROM event WHERE type = 'INVESTIGATION'")}
    known = {"complaint": complaints, "recall": recalls, "investigation": cases,
             "test": cohorts, "baseline": labels,
             "mechanism": {MECHANISM.id}}  # fmt: skip
    rows = con.execute("SELECT text, refs FROM statement").fetchall()
    assert rows
    for text, refs in rows:
        assert json.loads(refs), text
        for ref in json.loads(refs):
            assert ref["id"] in known[ref["type"]], text
    sections = get(api, f"/signals/{JEEP}/dossier")["sections"]
    said = [x["text"] for x in sections["AGAINST"]]  # type: ignore[index]
    assert any("may come from the same person" in s for s in said)  # 10128091 and 10128093
    assert all(sections.values())  # type: ignore[attr-defined]


def test_a_sentence_without_evidence_is_refused() -> None:
    facts = SignalFacts(
        mechanism=MECHANISM, make="JEEP", family="COMMANDER", first_year=2006, last_year=2006,
        state="ABSTAINED", codes=(), alone=None, corrected=None, cohort_id="", complaints=0,
        reports=0, expected=1.0, reports_when_flagged=None, first_month=None, keys=(), links=(),
        baselines=(),
        recall=None, known=(), decisions=(), details=(), citations=(),
        peers=None, publicity=None, widely_known=None,
    )  # fmt: skip
    with pytest.raises(ValueError, match="no evidence"):
        statements(facts)


# Similar vehicles and publicity --------------------------------------------------------------


def test_reports_after_the_news_are_counted_separately(released: Config) -> None:
    cohort = Cohort("JEEP", "GRAND CHEROKEE", 2005, 2006)
    keys = ["10101116", "10103300", "10116788", "10128091"]
    with connect(released) as con:
        (gm,) = known_events(con, MECHANISM.id)
        assert (gm.number, gm.day) == ("14V047000", date(2014, 2, 11))
        early = measure_publicity(con, [gm], keys, cohort, "2005-12")
        assert early is not None and (early.after, early.share) == (0, 0.0)
        # The same reports, had the first public event come before most of them.
        sooner = PublicEvent("investigation", "X", date(2004, 12, 1))
        late = measure_publicity(con, [gm, sooner], keys, cohort, "9999-12")
        assert late is not None and late.event == sooner
        assert (late.after, late.reports) == (3, 4)
        # Nothing after the chosen month is used.
        then = measure_publicity(con, [sooner], keys, cohort, "2004-11")
        assert then is not None and (then.after, then.reports) == (0, 1)
        assert measure_publicity(con, [], keys, cohort, "9999-12") is None


def test_similar_vehicles_are_counted_for_the_same_years(released: Config) -> None:
    cohort = Cohort("JEEP", "GRAND CHEROKEE", 2005, 2006)
    with connect(released) as con:
        peers = compare_with_peers(con, MECHANISM, set(QUOTES), cohort, "9999-12", 1)
        rows = con.execute(
            "SELECT make, count(*) FROM incident WHERE prod_type = 'V' AND family IS NOT NULL"
            " AND model_year IN (2005, 2006) AND family <> 'GRAND CHEROKEE'"
            " AND visible_from BETWEEN '2003-01-01' AND '2014-12-31' GROUP BY 1"
        ).fetchall()
        assert peers.complaints == sum(n for _, n in rows)
        assert peers.reports == 2
        assert peers.models == 1  # both are Cobalts
        assert compare_with_peers(con, MECHANISM, set(QUOTES), cohort, "2004-12", 1).reports == 0


def test_the_dossier_says_where_a_link_comes_from(api: TestClient) -> None:
    said = [x["text"] for x in get(api, f"/signals/{JEEP}/dossier")["sections"]["AGAINST"]]  # type: ignore[index]
    sources = (
        "The links to airbag deployment, brakes and power steering come from recall 14V438000, "
    )
    assert any(s.startswith(sources) for s in said)  # Jeep's own recall, not GM's
    # The one denial in the fixtures, 10480814, is about a Commander. The repeated pair is not.
    assert said[-1].startswith("We also checked for denials, ")
    assert "repeated reports" not in said[-1]
    limits = [x["text"] for x in get(api, f"/signals/{JEEP}/dossier")["sections"]["LIMITS"]]  # type: ignore[index]
    assert any("before recall 14V047000 made this failure widely known" in s for s in limits)


# Links between failures ---------------------------------------------------------------------


def detail(key: str, *marks: tuple[str, str]) -> Detail:
    span = Span(0, 1, "x", False)
    return Detail(key, "t", "m", "a", tuple(Mark(k, v, span) for k, v in marks), ())


def test_reported_together_needs_three_complaints_and_gives_no_order() -> None:
    both = (("FAILURE", "PROPULSION:LOSS"), ("FAILURE", "BRAKING:LOSS"))
    (two,) = reported_links("PROPULSION", [detail("a", *both), detail("b", *both)], 3)
    assert two.status == "REJECTED_UNSUPPORTED"
    details = [detail(k, *both) for k in "aabc"]
    (three,) = reported_links("PROPULSION", details, 3)
    assert (three.type, three.status, three.incidents) == ("CO_REPORTED", "ACTIVE", ("a", "b", "c"))


def test_an_order_needs_both_failures_quoted_in_the_same_complaint() -> None:
    order = ("ORDER", "PROPULSION>BRAKING")
    only_one_end = [detail(k, ("FAILURE", "PROPULSION:LOSS"), order) for k in "abc"]
    assert reported_links("PROPULSION", only_one_end, 3) == []
    ends = (("FAILURE", "PROPULSION:LOSS"), ("FAILURE", "BRAKING:LOSS"), order)
    kinds = {x.type for x in reported_links("PROPULSION", [detail(k, *ends) for k in "abc"], 3)}
    assert kinds == {"CO_REPORTED", "REPORTED_SEQUENCE"}


def test_a_joined_complaint_needs_an_exact_quote_for_each_failure() -> None:
    join = load_join(MECHANISM.id)
    assert join is not None
    engine = ("FAILURE", "PROPULSION:LOSS")
    bags = ("FAILURE", "OCCUPANT_RESTRAINT_DEPLOYMENT:LOSS")
    assert reports_both(detail("a", engine, bags), join)
    assert not reports_both(detail("a", engine), join)
    surged = ("FAILURE", "PROPULSION:UNINTENDED")
    assert not reports_both(detail("a", surged, bags), join)
    assert load_join("bench-pe25008") is None


def test_joined_words_find_the_known_complaint(released: Config) -> None:
    join = load_join(MECHANISM.id)
    assert join is not None
    with connect(released) as con:
        found = {c.incident_key for c in matching(con, MECHANISM, join.all_of)}
    assert "10169851" in found
    assert "10101116" not in found


def test_explanations_come_from_stored_documents(released: Config) -> None:
    with connect(released) as con:
        links = explained_links(released, con, MECHANISM.id)
        documents = [x.document for x in links if x.document]
        assert len(documents) == len(links) > 0
        assert explained_links(released, con, "bench-pe25008") == []
    recalls = [d for d in documents if d.kind == "RECALL_RECORD"]
    assert all(d.visible_from and d.visible_from.year == 2014 for d in recalls)
    (letter,) = [d for d in documents if d.kind == "PART_573_LETTER"]
    assert letter.visible_from is None
    page = load_filing(released, letter.number).pages[(letter.page or 0) - 1]
    assert page[letter.start : letter.stop] == letter.quote


def test_a_letter_with_no_known_release_date_stays_out_of_past_views(api: TestClient) -> None:
    def kinds(path: str) -> list[str]:
        links = get(api, path)["links"]
        return [x["document"]["kind"] for x in links if x["document"]]  # type: ignore[attr-defined]

    assert "PART_573_LETTER" in kinds(f"/signals/{JEEP}/chain")
    assert set(kinds(f"/signals/{JEEP}/chain?as_of=2014-12")) == {"RECALL_RECORD"}
    name = "14V047-PART573-2014-02-07"
    found = get(api, f"/documents/{name}")
    cobalt = "key-contact-shutoff--chevrolet-cobalt"
    assert found["type"] == "FILING"
    assert found["used_by"] == [cobalt, JEEP]
    for signal, own in ((cobalt, True), (JEEP, False)):
        links = get(api, f"/signals/{signal}/chain")["links"]
        (letter,) = [x["document"] for x in links  # type: ignore[attr-defined]
                     if x["document"] and x["document"]["kind"] == "PART_573_LETTER"]  # fmt: skip
        assert letter["covers_vehicle"] is own
    version = found["versions"][0]["id"]  # type: ignore[index]
    pages = get(api, f"/documents/{name}/versions/{version}")["pages"]
    assert "airbags not deploying" in pages[0]  # type: ignore[index]
    get(api, f"/documents/{name}?as_of=2020-01", 404)


def test_an_altered_explanation_quote_stops_the_build(released: Config) -> None:
    con = duckdb.connect()
    con.execute("CREATE TABLE recall(campaign VARCHAR, visible_from DATE, defect VARCHAR,"
                " consequence VARCHAR)")  # fmt: skip
    con.execute("INSERT INTO recall VALUES ('14V047000', DATE '2014-02-11', 'other', 'words')")
    with pytest.raises(ValueError, match="not in recall"):
        explained_links(released, con, MECHANISM.id)
    with pytest.raises(ValueError, match="not in 14V047"):
        load_filing(released, "14V047-PART573-2014-02-07").find("airbags will not deploy")


def test_a_bulletin_is_about_the_vehicles_it_names(released: Config) -> None:
    with connect(released) as con:
        links = explained_links(released, con, "wet-weather-shutoff")
    cross = Cohort("TOYOTA", "COROLLA CROSS", 2021, 2023)
    for cohort, own in ((cross, True), (Cohort("TOYOTA", "RAV4", 2022, 2024), False),
                        (replace(cross, first_year=2024, last_year=2026), False)):  # fmt: skip
        (link,) = for_vehicle(links, cohort, set())
        assert link.document is not None
        assert link.document.covers_vehicle is own
        assert link.document.quote.endswith("Intermittent No Restart During Wiper Operation")


# Past views ---------------------------------------------------------------------------------


def test_nothing_later_than_the_chosen_month_is_shown(api: TestClient) -> None:
    month = "2005-04"
    timeline = get(api, f"/signals/{JEEP}/timeline?as_of={month}")
    reports = timeline["reports"]
    assert [r["key"] for r in reports] == ["10101116", "10103300", "10116788"]  # type: ignore[attr-defined]
    assert all(x["month"] <= month for x in timeline["looks"])  # type: ignore[attr-defined]
    assert all(x["day"][:7] <= month for x in timeline["events"])  # type: ignore[attr-defined]
    chain = get(api, f"/signals/{JEEP}/chain?as_of={month}")
    assert chain["links"] == []
    assert get(api, f"/signals/{JEEP}/chain?as_of=2014-08")["links"]
    get(api, f"/documents/14V438000?as_of={month}", 404)
    assert get(api, "/documents/14V438000")["visible_from"] == "2014-07-21"


def test_the_past_queue_does_not_leak_the_future(api: TestClient) -> None:
    past = get(api, "/signals?as_of=2005-07")
    assert past["items"][0]["id"] == JEEP  # type: ignore[attr-defined]
    for item in past["items"]:  # type: ignore[attr-defined]
        assert item["recalled_later"] is None and item["months_ahead"] is None
        assert item["severity"] is None and item["hypothesis"] is None
    assert get(api, "/signals?as_of=2004-01")["items"] == []


# The rest of the API ------------------------------------------------------------------------


def test_marked_pieces_join_back_into_the_text(api: TestClient) -> None:
    text = "ABCDEFGH"
    spans = [{"start": 1, "stop": 5}, {"start": 3, "stop": 6}]
    pieces = segments(text, spans)
    assert "".join(p["text"] for p in pieces) == text
    assert [p["marks"] for p in pieces] == [[], [0], [0, 1], [1], []]
    assert segments("", []) == []
    complaint = get(api, "/complaints/10101116")
    assert complaint["source_url"].endswith("odinumber=10101116")  # type: ignore[attr-defined]
    marks = complaint["marks"]
    assert {m["kind"] for m in marks} == {"MECHANISM", "CONDITION"}  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("path", "status", "code"),
    [
        ("/signals/none", 404, "NOT_FOUND"),
        ("/complaints/1", 404, "NOT_FOUND"),
        ("/trust?mechanism=none", 404, "NOT_FOUND"),
        ("/nowhere", 404, "NOT_FOUND"),
        ("/signals?limit=1000", 422, "VALIDATION"),
        ("/signals?as_of=2005-13", 422, "VALIDATION"),
        ("/explore?text=a", 422, "VALIDATION"),
    ],
)
def test_errors_share_one_shape(api: TestClient, path: str, status: int, code: str) -> None:
    error = get(api, path, status)["error"]
    assert error["code"] == code  # type: ignore[index]
    assert error["message"]  # type: ignore[index]


@pytest.mark.parametrize("text", ['" OR 1=1', "knee AND", "NEAR(knee", "*", "'; DROP TABLE signal"])
def test_search_text_is_never_run_as_a_query(api: TestClient, text: str) -> None:
    assert api.get("/api/v1/explore", params={"text": text.ljust(2)}).status_code == 200


def test_plain_words_find_the_mechanism(api: TestClient) -> None:
    body = {"text": "my knee hit the key ring and the engine died"}
    draft = api.post("/api/v1/mechanisms:draft", json=body).json()
    assert draft["suggested"]["FUNCTION"][0]["node"] == "IGNITION_KEY_CONTROL"
    assert draft["studied"][0]["id"] == MECHANISM.id
    found = api.post("/api/v1/mechanisms:search", json={"mechanism_id": MECHANISM.id}).json()
    assert found["vehicles"][0]["signal_id"] == JEEP
    nothing = api.post("/api/v1/mechanisms:search", json={"words": ["submarine"]}).json()
    assert nothing["status"] == "NO_EVIDENCE"
    assert api.post("/api/v1/mechanisms:search", json={}).status_code == 422


def test_decisions_are_kept_and_never_edited(api: TestClient) -> None:
    path = f"/api/v1/signals/{JEEP}/decisions"
    version = api.get(f"/api/v1/signals/{JEEP}/dossier").json()["version"]
    body = {"dossier_version": version, "analyst": "Test", "decision": "MONITOR",
            "reasons": ["NEEDS_MORE_REPORTS"]}  # fmt: skip
    first = api.post(path, json=body)
    assert first.status_code == 201
    second = api.post(path, json=body | {"decision": "ESCALATE"}).json()
    assert second["supersedes"] == first.json()["id"]
    assert [d["decision"] for d in api.get(path).json()["items"]] == ["ESCALATE", "MONITOR"]
    assert api.post(path, json=body | {"dossier_version": "old"}).status_code == 409
    assert api.post(path, json=body | {"reasons": []}).status_code == 422


def test_the_hosted_site_stores_no_decisions(results: Path) -> None:
    with TestClient(create_app(results)) as hosted:
        assert hosted.get(f"/api/v1/signals/{JEEP}/decisions").status_code == 403


# Safety -------------------------------------------------------------------------------------

PRIVATE_FIELDS = {"vin", "dealer_name", "dealer_tel", "dealer_city", "dealer_state", "dealer_zip",
                  "vehicle_operator", "city", "state_of_incident"}  # fmt: skip


def names_in(value: object) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {n for v in value.values() for n in names_in(v)}
    if isinstance(value, list):
        return {n for v in value for n in names_in(v)}
    return set()


def test_no_reply_has_a_field_for_private_details(api: TestClient) -> None:
    paths = ["/health", "/mechanisms", "/signals", "/benchmark", "/about", "/complaints/10101116",
             "/documents/14V438000", f"/trust?mechanism={MECHANISM.id}", "/explore?text=knee",
             *(f"/signals/{JEEP}{x}" for x in ("", "/timeline", "/dossier", "/chain", "/tests",
                                               "/component-view", "/reports"))]  # fmt: skip
    for path in paths:
        assert not names_in(get(api, path)) & PRIVATE_FIELDS, path


def test_replies_can_run_nothing_in_a_browser(api: TestClient) -> None:
    for path in ("/api/v1/complaints/10101116", "/api/v1/nowhere"):
        headers = api.get(path).headers
        assert headers["content-type"].startswith("application/json")
        assert headers["x-content-type-options"] == "nosniff"
        assert "default-src 'none'" in headers["content-security-policy"]


def test_oversized_requests_are_refused(api: TestClient) -> None:
    for path, body in (("search", {"words": ["knee"] * 13}), ("draft", {"text": "k" * 301})):
        assert api.post(f"/api/v1/mechanisms:{path}", json=body).status_code == 422


def test_a_failure_says_nothing_about_the_inside(results: Path, tmp_path: Path) -> None:
    broken = tmp_path / "broken.sqlite"
    broken.write_bytes(results.read_bytes())
    with sqlite3.connect(broken) as con:
        con.execute("DROP TABLE complaint")
    with TestClient(create_app(broken), raise_server_exceptions=False) as c:
        response = c.get("/api/v1/complaints/10101116")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "ERROR"
    assert "sqlite" not in response.text and "no such table" not in response.text


# Measurements and the benchmark -------------------------------------------------------------


def test_the_trust_page_has_its_numbers(api: TestClient) -> None:
    trust = get(api, f"/trust?mechanism={MECHANISM.id}")
    assert trust["outcomes"] == {"COUNTED": len(QUOTES), "NOT_REPORTED": len(NOT_REPORTED)}
    assert trust["agreement"]["hits"] == len(QUOTES)  # type: ignore[index]
    years = {y["year"]: y for y in trust["selected_by_year"]}  # type: ignore[attr-defined]
    assert years[2006]["complaints"] == 5
    assert years[2006]["selected"] == 4  # 10169851 never mentions a key or ignition


def test_labels_are_scored_and_say_who_made_them(released: Config, api: TestClient) -> None:
    labels: Any = get(api, f"/trust?mechanism={MECHANISM.id}")["labels"]
    assert labels["labelled_by"] == "The test's author"
    assert (labels["labelled"], labels["unsure"]) == (len(QUOTES) + len(NOT_REPORTED) - 1, 1)
    final = labels["methods"]["final decision"]
    assert (final["precision"]["value"], final["recall"]["value"]) == (1.0, 1.0)
    assert score(released, load_mechanisms()["wet-weather-shutoff"]) is None  # nobody labelled it


def test_placebo_words_go_through_the_same_test(released: Config, api: TestClient) -> None:
    placebo = get(api, f"/signals/{JEEP}/tests")["calibration"]["placebo"]  # type: ignore[index]
    assert [w["word"] for w in placebo["words"]] == placebo_words()
    counts = {w["word"]: w["complaints"] for w in placebo["words"]}
    params = scope_params(MECHANISM)
    with connect(released) as con:
        (texts,) = con.execute(
            f"SELECT list(DISTINCT incident_key || ' ' || text) FROM incident"
            f" JOIN narrative USING (incident_key) WHERE {STUDY}", params,
        ).fetchone()  # type: ignore[misc]  # fmt: skip
    for word in ("WIFE", "FRIDAY", "SON"):
        hits = {t.split()[0] for t in texts if re.search(rf"\b{word}S?\b", t.upper())}
        assert counts[word] == len(hits)
    assert placebo["flagged"] == sum(len(w["flagged"]) for w in placebo["words"])


def test_intervals_match_published_values() -> None:
    # Clopper-Pearson for 0 of 1,000 and 5 of 10.
    assert exact_interval(0, 1000) == pytest.approx((0.0, 0.003682), abs=1e-6)
    assert exact_interval(5, 10) == pytest.approx((0.187086, 0.812914), abs=1e-6)


def test_who_flagged_first() -> None:
    def flag(result: str, month: str | None) -> dict[str, object]:
        return {"result": result, "month": month}

    hit = flag("HIT", "2015-03")
    assert _compare(hit, flag("HIT", "2015-04")) == "AI_FIRST"
    assert _compare(hit, flag("HIT", "2015-02")) == "BASELINE_FIRST"
    assert _compare(hit, hit) == "TIE"
    assert _compare(hit, flag("WEAK", "2014-01")) == "AI_FIRST"  # an uncorrected flag is no flag
    assert _compare(flag("MISS", None), flag("WEAK", "2014-01")) == "BOTH_MISS"
    assert _months_ahead("2014-11", date(2015, 2, 20)) == 3


def test_flagged_dossiers_name_the_month_they_were_flagged(api: TestClient) -> None:
    signal = get(api, f"/signals/{JEEP}")
    assert signal["recalled_later"] == "14V438000"
    line = get(api, f"/signals/{JEEP}/dossier")["sections"]["FOR"][1]  # type: ignore[index]
    assert "after correcting for every vehicle" in line["text"]


KNEE = {"window": "past", "group": ["knee,knees,leg", "key,keys,ignition"]}


def test_a_word_test_counts_what_a_plain_search_counts(released: Config, api: TestClient) -> None:
    """The packed index must agree with reading every complaint in the ledger."""
    with connect(released) as con:
        rows = con.execute(
            f"""SELECT make, family, model_year, odino, lower(string_agg(text, ' '))
            FROM incident JOIN narrative USING (incident_key) WHERE {STUDY}
            GROUP BY ALL""",
            {"start": date(2003, 1, 1), "stop": date(2014, 2, 9),
             "first_year": 2003, "last_year": 2011},
        ).fetchall()  # fmt: skip
    both = re.compile(r"(?=.*\b(knees?|legs?)\b)(?=.*\b(keys?|ignitions?)\b)", re.S)
    wanted = {(m, f, y, o) for m, f, y, o, text in rows if both.match(text)}
    assert len(wanted) > 5
    found = api.get("/api/v1/word-tests", params=KNEE).json()
    assert (found["status"], found["basis"]) == ("FOUND", "WORDS_ONLY")
    assert (found["matched"], found["searched"]) == (len(wanted), len(rows))
    assert found["caution"]
    for v in found["vehicles"]:
        years = range(v["first_year"], v["last_year"] + 1)
        mine = {o for m, f, y, o in wanted if (m, f) == (v["make"], v["family"]) and y in years}
        assert v["reports"] == len(mine) == v["timeline"][-1]["reports"]
        where = {k: v[k] for k in ("make", "family", "first_year", "last_year")}
        behind = api.get("/api/v1/word-tests/complaints", params=KNEE | where | {"limit": 50})
        assert {i["odino"] for i in behind.json()["items"]} == mine


def test_word_test_text_shows_the_words_that_matched() -> None:
    text = json.loads((FIXTURES / "14V047-PART573-2014-02-07.json").read_text())[0]
    pieces = mark(text, as_query([["recall", "recalls"]]))
    assert "".join(p["text"] for p in pieces) == text
    marked = [p["text"].lower() for p in pieces if p["marks"]]
    assert marked and all(m.startswith("recall") for m in marked)


def test_words_that_match_nothing_say_so(api: TestClient) -> None:
    found = api.get("/api/v1/word-tests", params={"window": "past", "group": "submarine"}).json()
    assert (found["status"], found["matched"], found["vehicles"]) == ("NO_EVIDENCE", 0, [])


@pytest.mark.parametrize(
    "group", ['"x', "a OR b", "knee*", "", "a,,b", "text:knee", ",".join("abcdefghijkl")]
)
def test_a_word_test_accepts_only_plain_words(api: TestClient, group: str) -> None:
    assert api.get("/api/v1/word-tests", params={"group": group}).status_code == 422
    assert api.get("/api/v1/word-tests", params={"group": ["knee"] * 5}).status_code == 422
    assert (
        api.get("/api/v1/word-tests", params={"window": "../x", "group": "a1"}).status_code == 404
    )


def test_a_sentence_becomes_groups_the_visitor_can_edit(api: TestClient) -> None:
    def ask(text: str) -> dict[str, list[object]]:
        reply: dict[str, list[object]] = api.get(
            "/api/v1/word-tests/words", params={"text": text}
        ).json()
        return reply

    first = [g[0] for g in ask("My car shuts off when my knee hits the key")["groups"]]  # type: ignore[index]
    assert first == ["stall", "knee", "key"]
    lights = [g[0] for g in ask("headlights go out at night")["groups"]]  # type: ignore[index]
    assert lights == ["headlight", "out", "night"]
    sunroof = ask("the sunroof shattered")
    assert sunroof == {"groups": [["sunroof"], ["shattered"]], "left_out": [], "named": None}
    assert ask("sunroof glass mirror hinge bolt")["left_out"] == ["bolt"]
    assert ask("my car")["groups"] == []


def test_official_records_come_with_a_vehicle(api: TestClient) -> None:
    where = {"make": "Jeep", "family": "Commander", "first_year": 2006, "last_year": 2007}
    items = api.get("/api/v1/vehicles/official", params=where).json()["items"]
    numbers = [i["number"] for i in items]
    assert "PE14017" in numbers and "14V438000" in numbers
    assert [i["day"] for i in items] == sorted(i["day"] for i in items)
    where["first_year"] = where["last_year"] = 1995
    assert api.get("/api/v1/vehicles/official", params=where).json()["items"] == []


def test_the_watchlist_shows_the_counts_a_word_test_gives(
    released: Config, api: TestClient, tmp_path: Path
) -> None:
    """The fixtures hold only old complaints, so the fixed patterns run on the older window here."""
    folder = search_folder(released)
    copied = tmp_path / "search"
    shutil.copytree(folder, copied)
    listed = load_watchlist().model_copy(update={"window": "past"})
    build_watchlist(released, copied, listed)
    stored = json.loads((copied / "watchlist.json").read_text())
    assert stored["look_ahead"] is None
    assert {p["id"] for p in stored["patterns"]} == {p.id for p in listed.patterns}
    assert len(stored["placebo"]["words"]) == 20
    for pattern in stored["patterns"]:
        group = [",".join(g) for g in pattern["groups"]]
        test = api.get("/api/v1/word-tests", params={"window": "past", "group": group}).json()
        assert test["matched"] == pattern["matched"]
        reports = {(v["make"], v["family"], v["first_year"], v["last_year"]): v["reports"]
                   for v in test["vehicles"]}  # fmt: skip
        for i in (i for i in stored["items"] if i["pattern"] == pattern["id"]):
            key = (i["make"], i["family"], i["first_year"], i["last_year"])
            assert reports.get(key, i["reports"]) == i["reports"]


def test_the_watchlist_carries_its_warnings(api: TestClient) -> None:
    reply = api.get("/api/v1/watchlist").json()
    assert reply["basis"] == "WORDS_ONLY" and len(reply["notes"]) == 3
    assert api.get("/api/v1/watchlist/look-ahead").status_code == 404


def test_the_look_ahead_odds_ratio_by_hand() -> None:
    """Two groups of similar vehicles, with made-up counts chosen so the sums are easy."""
    rows = []
    # stratum, flagged, followed, pairs
    first = [(0, 1, 1, 4), (0, 1, 0, 6), (0, 0, 1, 2), (0, 0, 0, 8)]
    second = [(1, 1, 1, 3), (1, 1, 0, 7), (1, 0, 1, 1), (1, 0, 0, 9)]
    for stratum, flagged, after, n in first + second:
        rows += [(stratum, flagged, after)] * n
    s, f, a = np.array(rows).T
    pairs = Pairs(np.arange(s.size), s, f == 1, np.arange(s.size), np.zeros(s.size, bool), a == 1)
    found = compare(pairs)
    # (4*8 + 3*9) / (6*2 + 7*1), and (10*0.2 + 10*0.1) / 20
    assert found["odds_ratio"] == round(59 / 19, 2)
    assert found["similar_share"] == 0.15
    assert found["interval"][0] < found["odds_ratio"] < found["interval"][1]


def test_a_complaint_shows_the_ones_it_names(api: TestClient) -> None:
    """10116788 says "SAME AS 101001116 AND 10106060". The first number has a digit too many."""
    names = get(api, "/complaints/10116788")["names"]
    assert [(n["key"], n["visible_from"]) for n in names] == [("10106060", "2005-01-10")]  # type: ignore[attr-defined]


def test_cohorts_compare_reports_with_the_average_rate(api: TestClient) -> None:
    items = get(api, f"/signals/{JEEP}/cohorts")["items"]
    assert items
    for c in items:  # type: ignore[attr-defined]
        assert 0 < c["expected"] <= c["complaints"]
        assert c["ratio"] == pytest.approx(c["reports"] / c["expected"], abs=0.01)


def test_the_taxonomy_is_public(api: TestClient) -> None:
    found = get(api, "/taxonomy")
    assert found["version"] == "1.1.0"
    assert {"FUNCTION", "MODE", "CONDITION"} <= {str(i["axis"]) for i in found["items"]}  # type: ignore[attr-defined]


def test_a_rebuild_elsewhere_has_the_same_settings(released: Config, tmp_path: Path) -> None:
    assert released.model_copy(update={"data_dir": tmp_path}).digest == released.digest
    assert released.model_copy(update={"seed": released.seed + 1}).digest != released.digest
