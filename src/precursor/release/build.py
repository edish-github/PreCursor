"""Assemble the read-only results file that the API and the interface use.

Everything here is copied or counted from stored objects. No model writes any of it.
"""

from __future__ import annotations

import hashlib
import json
import lzma
import sqlite3
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import asdict
from datetime import UTC, date, datetime
from math import log10
from pathlib import Path
from typing import Any

import duckdb

from precursor.adapters.bulletins import PERIODS, source_name
from precursor.adapters.nhtsa import SOURCES, SnapshotRegistry
from precursor.bench import scoreboard
from precursor.chains import explained_links, for_vehicle, load_join, reported_links, reports_both
from precursor.config import Config
from precursor.context import PublicEvent, compare_with_peers, known_events, measure_publicity
from precursor.corpus import by_key, connect, default_masker, mask, selected_by_year
from precursor.dossier import Baseline, SignalFacts, months_between, statements
from precursor.filings import load_filing
from precursor.identity import squash
from precursor.masking import redact
from precursor.reader.decide import Decision
from precursor.reader.detail import Detail
from precursor.reader.run import Stage, load_decisions, load_details, load_readings
from precursor.recognition import RecallMatch, load_matches
from precursor.references import Citation, citations
from precursor.release.trust import measure
from precursor.runs import code_version
from precursor.signatures import LATEST_TAXONOMY, Mechanism, load_taxonomy
from precursor.stats.panel import Cohort
from precursor.stats.run import stats_path

HERE = Path(__file__).parent
SEVERITY = ("DEATH", "INJURY", "FIRE", "CRASH", "LOSS_OF_CONTROL", "STALL_IN_TRAFFIC", "NONE")


def results_path(config: Config) -> Path:
    return config.data / "release" / "results.sqlite"


def build_release(config: Config, mechanisms: Iterable[Mechanism]) -> dict[str, Any]:
    path = results_path(config)
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".partial")
    partial.unlink(missing_ok=True)
    summary: dict[str, Any] = {}
    with connect(config) as ledger, sqlite3.connect(partial) as out:
        out.executescript((HERE / "schema.sql").read_text())
        cited = citations(ledger)
        for mechanism in mechanisms:
            summary[mechanism.id] = _Builder(config, ledger, out, mechanism, cited).run()
        _citations(out, cited)
        _documents(ledger, out)
        _filings(config, out)
        _definitions(out)
        _benchmark(config, out)
        _rank(out)
        _meta(config, out)
        out.commit()
        out.execute("INSERT INTO complaint_text(complaint_text) VALUES ('optimize')")
        out.commit()
        out.execute("VACUUM")
    partial.replace(path)
    path.with_name(path.name + ".xz").write_bytes(lzma.compress(path.read_bytes(), preset=3))
    summary["bytes"] = path.stat().st_size
    summary["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    return summary


def _insert(out: sqlite3.Connection, table: str, rows: Iterable[tuple[Any, ...]]) -> None:
    rows = list(rows)
    if rows:
        marks = ", ".join("?" * len(rows[0]))
        out.executemany(f"INSERT INTO {table} VALUES ({marks})", rows)


class _Builder:
    def __init__(
        self,
        config: Config,
        ledger: duckdb.DuckDBPyConnection,
        out: sqlite3.Connection,
        mechanism: Mechanism,
        cited: list[Citation],
    ) -> None:
        self.cited = cited
        self.config, self.ledger, self.out, self.mechanism = config, ledger, out, mechanism
        self.decisions = load_decisions(config, mechanism)
        self.details = load_details(config, mechanism)
        join = load_join(mechanism.id)
        read_for_both = load_details(config, mechanism, Stage.JOINED) if join else {}
        self.joined = [d for d in read_for_both.values() if join and reports_both(d, join)]
        self.recalls = load_matches(ledger, mechanism.id)
        self.explained = explained_links(config, ledger, mechanism.id)
        self.publicity = known_events(ledger, mechanism.id)
        self.counted = {d.incident_key for d in self.decisions.values() if d.outcome == "COUNTED"}

    def run(self) -> dict[str, Any]:
        with duckdb.connect(str(stats_path(self.config, self.mechanism)), read_only=True) as stats:
            vehicles = self.vehicles = self._complaints()
            signals = self._signals(stats, vehicles)
            self._decisions(vehicles, signals)
            self._mechanism(stats)
        measured = measure(self.config, self.mechanism)
        measured["selected_by_year"] = selected_by_year(self.ledger, self.mechanism)
        measured["example"] = self._example()
        for key, value in measured.items():
            self.out.execute(
                "INSERT INTO trust VALUES (?, ?, ?)", (self.mechanism.id, key, json.dumps(value))
            )
        return {"signals": len(signals), "counted": len(self.counted)}

    def _example(self) -> dict[str, str] | None:
        """What the AI was sent for one counted complaint: the shortest that names its vehicle."""
        masker = default_masker()
        read = [(c, mask(masker, c).text) for c in by_key(self.ledger, sorted(self.counted))]
        named = [
            (len(c.text), c.incident_key, sent)
            for c, sent in read
            if "[YEAR] [MAKE] [MODEL]" in sent
        ]
        if not named:
            return None
        _, key, sent = min(named)
        return {"key": key, "sent": redact(sent)}

    # Complaints -----------------------------------------------------------------------------

    def _complaints(self) -> dict[str, tuple[str, str]]:
        """Store every narrative the AI read as a candidate. Returns its make and family."""
        keys = sorted(
            {d.incident_key for d in self.decisions.values()}
            | {d.incident_key for d in self.joined}
        )
        rows = self.ledger.execute(
            """SELECT incident_key, odino, make, family, model_raw, model_year, visible_from,
              visibility_basis, ldate, faildate, crash, fire, injured, deaths, components,
              intake_channel, arg_min(text, version_no), arg_min(text_sha256, version_no)
            FROM incident JOIN narrative USING (incident_key)
            WHERE incident_key IN (SELECT unnest(?)) GROUP BY ALL ORDER BY incident_key""",
            [keys],
        ).fetchall()
        known = {k for (k,) in self.out.execute("SELECT key FROM complaint")}
        for r in rows:
            if r[0] in known:
                continue
            text = redact(r[16])
            values = (
                *r[:6],
                _day(r[6]),
                r[7],
                _day(r[8]),
                _day(r[9]),
                int(r[10] or 0),
                int(r[11] or 0),
                r[12],
                r[13],
                json.dumps([c.strip() for c in r[14] or []]),
                r[15],
                text,
                r[17],
                int(text != r[16]),
            )
            known.add(r[0])
            row_id = len(known)
            _insert(self.out, "complaint", [(row_id, *values)])
            _insert(self.out, "complaint_text(rowid, text)", [(row_id, text)])
        return {r[0]: (r[2], r[3]) for r in rows}

    def _decisions(self, vehicles: dict[str, tuple[str, str]], signals: dict[Any, str]) -> None:
        for d in self.decisions.values():
            signal = signals.get(vehicles[d.incident_key])
            _insert(
                self.out,
                "decision",
                [(d.incident_key, self.mechanism.id, d.outcome, d.basis, signal)],
            )
            _insert(self.out, "reading", self._readings(d))
            _insert(self.out, "span", self._spans(d))
        for found in self.joined:
            signal = signals.get(vehicles[found.incident_key])
            _insert(self.out, "joined", [(found.incident_key, self.mechanism.id, signal)])
            if found.incident_key not in self.counted:  # otherwise already stored above
                _insert(self.out, "span", self._marks(found))

    def _readings(self, d: Decision) -> list[tuple[Any, ...]]:
        return [
            (
                d.incident_key,
                self.mechanism.id,
                i,
                r.model,
                r.raw_verdict,
                r.verdict,
                int(r.denied),
                json.dumps(r.rejected),
                r.artifact_id,
            )
            for i, r in enumerate(d.readings, 1)
        ]

    def _spans(self, d: Decision) -> list[tuple[Any, ...]]:
        source = next((r for r in d.readings if r.verdict == "yes"), None)
        rows = []
        if source:
            for kind, span in (("MECHANISM", d.failure), ("CONDITION", d.condition)):
                if span:
                    rows.append((kind, "", span, source.model, source.artifact_id))
        spans = [
            (d.incident_key, self.mechanism.id, k, v, s.start, s.end, redact(s.quote), m, a)
            for k, v, s, m, a in rows
        ]
        found = self.details.get(f"{d.incident_key}|{d.text_sha256}")
        return spans + (self._marks(found) if found else [])

    def _marks(self, d: Detail) -> list[tuple[Any, ...]]:
        return [
            (
                d.incident_key, self.mechanism.id, m.kind, m.value, m.span.start, m.span.end,
                redact(m.span.quote), d.model, d.artifact_id,
            )
            for m in d.marks
        ]  # fmt: skip

    # Signals --------------------------------------------------------------------------------

    def _signals(
        self, stats: duckdb.DuckDBPyConnection, vehicles: dict[str, tuple[str, str]]
    ) -> dict[tuple[str, str], str]:
        by_vehicle: dict[tuple[str, str], list[str]] = defaultdict(list)
        for key in sorted(self.counted):
            by_vehicle[vehicles[key]].append(key)
        signals = {}
        for (make, family), keys in sorted(by_vehicle.items()):
            cohorts = stats.execute(
                """SELECT cohort_id, first_year, last_year, registered_month, alone_month,
                  corrected_month, complaints, reports, expected, peak_log10_e FROM hypothesis
                WHERE source_kind = 'MECHANISM' AND make = ? AND family = ? AND reports > 0
                ORDER BY corrected_month NULLS LAST, alone_month NULLS LAST,
                  last_year - first_year, peak_log10_e DESC, cohort_id""",
                [make, family],
            ).fetchall()
            if cohorts:
                signal_id = f"{self.mechanism.id}--{make}-{family}".lower().replace(" ", "-")
                signals[(make, family)] = signal_id
                self._signal(stats, signal_id, make, family, cohorts, keys)
        return signals

    def _signal(
        self,
        stats: duckdb.DuckDBPyConnection,
        signal_id: str,
        make: str,
        family: str,
        cohorts: list[Any],
        keys: list[str],
    ) -> None:
        lead = cohorts[0]
        cohort_id, first_year, last_year, _, alone, corrected = lead[:6]
        looks = stats.execute(
            """SELECT cohort_id, month, complaints, reports, log10_e, hypotheses, alone, corrected
            FROM look WHERE source_kind = 'MECHANISM' AND cohort_id = ? ORDER BY month""",
            [cohort_id],
        ).fetchall()
        _insert(self.out, "look", ((signal_id, *r[:6], int(r[6]), int(r[7])) for r in looks))
        _insert(self.out, "cohort", ((signal_id, *c) for c in cohorts))

        months = self._months(keys, first_year, last_year)
        until = corrected or alone or "9999-12"
        in_time = [m for m in months if m <= until]
        codes = []
        if len(in_time) < self.config.statistics.min_incidents:
            codes.append("LOW_SUPPORT")
        if len(set(in_time)) < self.config.statistics.min_months:
            codes.append("SINGLE_PERIOD")
        if lead[9] < -log10(self.config.statistics.alpha) or not (codes or corrected or alone):
            codes.append("EVIDENCE_BELOW_THRESHOLD")
        matches = self._matches(make, family, first_year, last_year)
        own = self._events(signal_id, make, family, first_year, last_year, matches)
        cohort = Cohort(make, family, first_year, last_year)
        publicity = measure_publicity(self.ledger, [*self.publicity, *own], keys, cohort, until)
        if publicity and publicity.share > self.config.statistics.max_publicity_share:
            codes.append("PUBLICITY_DOMINATED")
        state = "ABSTAINED" if codes else "FLAGGED" if corrected else "WATCH"

        flagged_on = corrected or alone
        known = [m for m in matches if flagged_on and f"{m.visible_from:%Y-%m}" <= flagged_on]
        later = [m for m in matches if m not in known]
        recall = later[0] if later else None
        baselines = self._baselines(stats, signal_id, cohort_id, keys)
        details = [d for d in self.details.values() if d.incident_key in set(keys)]
        described = [*details, *self._joined_for(make, family)]
        links = reported_links(
            self.mechanism.function, described, self.config.statistics.min_incidents
        )
        links += for_vehicle(self.explained, cohort, {m.campaign for m in matches})
        _insert(
            self.out,
            "link",
            (
                (
                    signal_id,
                    x.type,
                    x.source,
                    x.target,
                    len(x.incidents),
                    x.status,
                    json.dumps(x.incidents),
                    json.dumps(asdict(x.document), default=str) if x.document else None,
                )
                for x in links
            ),
        )
        facts = SignalFacts(
            mechanism=self.mechanism,
            make=make,
            family=family,
            first_year=first_year,
            last_year=last_year,
            state=state,
            codes=tuple(codes),
            alone=alone,
            corrected=corrected,
            cohort_id=cohort_id,
            complaints=lead[6],
            reports=lead[7],
            expected=lead[8],
            reports_when_flagged=len(in_time) if flagged_on else None,
            first_month=min(months, default=None),
            keys=tuple(keys),
            links=tuple(links),
            baselines=tuple(baselines),
            recall=recall,
            known=tuple(m.campaign for m in known),
            decisions=tuple(self._family(make, family)),
            details=tuple(details),
            citations=tuple(
                (c.source, c.target) for c in self.cited if {c.source, c.target} <= set(keys)
            ),
            peers=compare_with_peers(
                self.ledger,
                self.mechanism,
                self.counted,
                cohort,
                until,
                self.config.statistics.min_incidents,
            ),
            publicity=publicity,
            widely_known=min(self.publicity, key=lambda e: e.day, default=None),
        )
        _insert(self.out, "statement", ((signal_id, *row) for row in statements(facts)))
        ahead = months_between(flagged_on, recall.visible_from) if flagged_on and recall else None
        _insert(
            self.out,
            "signal",
            [
                (
                    signal_id,
                    self.mechanism.id,
                    make,
                    family,
                    state,
                    json.dumps(codes),
                    cohort_id,
                    first_year,
                    last_year,
                    alone,
                    corrected,
                    lead[6],
                    lead[7],
                    facts.reports_when_flagged,
                    lead[9],
                    facts.first_month,
                    recall.campaign if recall else None,
                    _day(recall.visible_from) if recall else None,
                    ahead,
                    json.dumps(facts.known),
                    self._severity(keys, details),
                    0,
                    facts.hypothesis,
                    publicity.share if publicity else 0.0,
                )
            ],
        )

    def _months(self, keys: list[str], first: int, last: int) -> list[str]:
        rows = self.ledger.execute(
            """SELECT strftime(visible_from, '%Y-%m') FROM incident
            WHERE incident_key IN (SELECT unnest(?)) AND model_year BETWEEN ? AND ? ORDER BY 1""",
            [keys, first, last],
        ).fetchall()
        return [m for (m,) in rows]

    def _matches(self, make: str, family: str, first: int, last: int) -> list[RecallMatch]:
        key = squash(family)
        found = {
            m.campaign: m
            for m in sorted(self.recalls, key=lambda m: m.visible_from, reverse=True)
            if m.make == make and m.family_key == key and first <= m.model_year <= last
        }
        return sorted(found.values(), key=lambda m: (m.visible_from, m.campaign))

    def _joined_for(self, make: str, family: str) -> list[Detail]:
        return [d for d in self.joined if self.vehicles[d.incident_key] == (make, family)]

    def _family(self, make: str, family: str) -> list[Decision]:
        keys = {
            k
            for (k,) in self.out.execute(
                "SELECT key FROM complaint WHERE make = ? AND family = ?", (make, family)
            )
        }
        return [d for d in self.decisions.values() if d.incident_key in keys]

    def _baselines(
        self,
        stats: duckdb.DuckDBPyConnection,
        signal_id: str,
        cohort_id: str,
        keys: list[str],
    ) -> list[Baseline]:
        """What keywords and component codes said about the same cohort.

        A code is comparable only if some of these complaints are filed under it. Other codes may
        flag the same vehicle, but for a different problem.
        """
        labels = self.ledger.execute(
            "SELECT DISTINCT unnest(components) FROM incident WHERE incident_key IN (SELECT unnest(?))",
            [keys],
        ).fetchall()
        filed = set()
        for (label,) in labels:
            parts = [p.strip() for p in label.split(":")]
            filed |= {":".join(parts[:n]) for n in range(1, len(parts) + 1)}
        rows = stats.execute(
            """SELECT source_kind, source, alone_month, corrected_month, complaints, reports
            FROM hypothesis WHERE source_kind <> 'MECHANISM' AND cohort_id = ?
            ORDER BY corrected_month NULLS LAST, alone_month NULLS LAST, source""",
            [cohort_id],
        ).fetchall()
        found = [
            Baseline(
                kind=kind,
                label=label,
                alone=alone,
                corrected=corrected,
                complaints=complaints,
                reports=reports,
                comparable=kind == "COMPONENT" and label in filed,
            )
            for kind, label, alone, corrected, complaints, reports in rows
        ]
        found = [b for b in found if b.comparable or b.kind == "KEYWORD"]
        _insert(
            self.out,
            "baseline",
            (
                (
                    signal_id,
                    b.kind,
                    b.label,
                    cohort_id,
                    b.alone,
                    b.corrected,
                    b.complaints,
                    b.reports,
                )
                for b in found
            ),
        )
        return found

    def _events(
        self,
        signal_id: str,
        make: str,
        family: str,
        first: int,
        last: int,
        matches: list[RecallMatch],
    ) -> list[PublicEvent]:
        """Store official actions on the same vehicle. Returns the ones about this mechanism."""
        quotes = {m.campaign: m.quote for m in matches}
        recalls = self.ledger.execute(
            """SELECT campaign, min(visible_from), min(components[1]) FROM recall r
            JOIN (SELECT DISTINCT make_raw, model_raw FROM incident WHERE make = ? AND family = ?) v
              ON r.make = v.make_raw AND r.model = v.model_raw
            WHERE model_year BETWEEN ? AND ? AND visible_from IS NOT NULL GROUP BY 1""",
            [make, family, first, last],
        ).fetchall()
        investigations = self.ledger.execute(
            """SELECT action_number, min(opened), min(subject), flatten(list(campaigns))
            FROM investigation i
            JOIN (SELECT DISTINCT make_raw, model_raw FROM incident WHERE make = ? AND family = ?) v
              ON i.make = v.make_raw AND i.model = v.model_raw
            WHERE model_year BETWEEN ? AND ? AND opened IS NOT NULL GROUP BY 1""",
            [make, family, first, last],
        ).fetchall()
        rows = [
            (signal_id, _day(d), "RECALL", n, title, int(n in quotes), quotes.get(n))
            for n, d, title in recalls
        ]
        rows += [
            (
                signal_id,
                _day(d),
                "INVESTIGATION",
                n,
                title,
                int(bool(set(c or []) & set(quotes))),
                None,
            )
            for n, d, title, c in investigations
        ]
        _insert(self.out, "event", sorted(rows, key=lambda r: (r[1], r[3])))
        return [
            PublicEvent(kind.lower(), number, date.fromisoformat(day))
            for _, day, kind, number, _, about, _ in rows
            if about and day
        ]

    def _severity(self, keys: list[str], details: list[Detail]) -> str:
        """The worst outcome in any counted complaint: official flags first, then quoted words."""
        row = self.ledger.execute(
            """SELECT bool_or(deaths > 0), bool_or(injured > 0), bool_or(fire), bool_or(crash)
            FROM incident WHERE incident_key IN (SELECT unnest(?))""",
            [keys],
        ).fetchone()
        assert row is not None  # noqa: S101
        found = {name for name, seen in zip(SEVERITY[:4], row, strict=True) if seen}
        found |= {m.value for d in details for m in d.marks if m.kind == "CONSEQUENCE"}
        return next((s for s in SEVERITY if s in found), "NONE")

    # Mechanism ------------------------------------------------------------------------------

    def _mechanism(self, stats: duckdb.DuckDBPyConnection) -> None:
        m = self.mechanism
        screened = load_readings(self.config, m, Stage.SCREEN)
        in_scope = stats.execute(
            "SELECT sum(complaints) FROM hypothesis WHERE source_kind = 'KEYWORD'"
            " AND first_year = last_year"
        ).fetchone()
        funnel = {
            "tested_complaints": int(in_scope[0]) if in_scope and in_scope[0] else 0,
            "read": len(screened),
            "first_reader_yes": sum(r.raw_verdict == "yes" for r in screened.values()),
            "counted": len(self.counted),
        }
        luck = stats.execute("SELECT result FROM calibration").fetchone()
        _insert(
            self.out,
            "mechanism",
            [
                (
                    m.id,
                    "BENCHMARK" if m.is_benchmark else "PRODUCT",
                    m.title,
                    m.definition,
                    json.dumps(m.includes),
                    json.dumps(m.excludes),
                    m.function,
                    m.mode,
                    m.condition,
                    m.origin,
                    m.fixed_on.isoformat(),
                    m.scope.model_dump_json(),
                    m.filter.model_dump_json(),
                    json.dumps(funnel),
                    luck[0] if luck else None,
                )
            ],
        )
        flagged = stats.execute("""SELECT source_kind, source, count(*),
            count(DISTINCT make || family),
            count(DISTINCT make || family) FILTER (later_recall IS NOT NULL)
          FROM hypothesis WHERE corrected_month IS NOT NULL GROUP BY ALL ORDER BY ALL""").fetchall()
        _insert(self.out, "source_summary", ((m.id, *r) for r in flagged))


def _citations(out: sqlite3.Connection, cited: list[Citation]) -> None:
    """Complaints that name, or are named by, a complaint in these results."""
    stored = {k for (k,) in out.execute("SELECT key FROM complaint")}
    rows = [c for c in cited if {c.source, c.target} & stored]
    _insert(
        out,
        "citation",
        ((c.source, _day(c.source_day), c.target, _day(c.target_day)) for c in rows),
    )


def _documents(ledger: duckdb.DuckDBPyConnection, out: sqlite3.Connection) -> None:
    """The full text of every recall a signal mentions."""
    numbers = {n for (n,) in out.execute("SELECT number FROM event WHERE type = 'RECALL'")}
    numbers |= {
        json.loads(d)["number"]
        for (d,) in out.execute("SELECT document FROM link WHERE document IS NOT NULL")
    }
    rows = ledger.execute(
        """SELECT campaign, min(manufacturer), min(visible_from), max(potentially_affected),
          min(defect), min(consequence), min(remedy)
        FROM recall WHERE campaign IN (SELECT unnest(?)) GROUP BY 1 ORDER BY 1""",
        [sorted(numbers)],
    ).fetchall()
    for number, maker, visible, affected, *texts in rows:
        shown = [redact(t or "") for t in texts]
        digest = hashlib.sha256("\n".join(shown).encode()).hexdigest()
        _insert(out, "document", [(number, maker, _day(visible), affected, *shown, digest)])


def _filings(config: Config, out: sqlite3.Connection) -> None:
    """The full text of every other official document a link quotes, page by page."""
    quoted = {
        d["number"]
        for (text,) in out.execute("SELECT document FROM link WHERE document IS NOT NULL")
        if (d := json.loads(text))["kind"] != "RECALL_RECORD"
    }
    for name in sorted(quoted):
        filing = load_filing(config, name)
        x = filing.listed
        pages = json.dumps([redact(p) for p in filing.pages], ensure_ascii=False)
        row = (
            name, x.kind, x.title, x.written.isoformat(), _day(x.visible_from), x.url,
            x.note, pages, x.text_sha256, x.file_sha256,
        )  # fmt: skip
        _insert(out, "filing", [row])


def _definitions(out: sqlite3.Connection) -> None:
    """Categories and studied mechanisms, indexed so plain words can find them."""
    for axis, content in load_taxonomy(LATEST_TAXONOMY).axes.items():
        for node, entry in content.nodes.items():
            row = (axis, node, entry.definition, entry.includes, entry.excludes)
            _insert(out, "taxonomy", [row])
            text = " ".join([node.replace("_", " "), entry.definition, entry.includes or ""])
            _insert(out, "definition_text", [(axis, node, text)])
    for name, title, definition, includes in out.execute(
        "SELECT id, title, definition, includes FROM mechanism ORDER BY id"
    ).fetchall():
        text = " ".join([title, definition, *json.loads(includes)])
        _insert(out, "definition_text", [("MECHANISM", name, text)])


def _benchmark(config: Config, out: sqlite3.Connection) -> None:
    for position, row in enumerate(scoreboard(config), 1):
        _insert(out, "benchmark_case", [(position, row["action_number"], json.dumps(row))])


def _rank(out: sqlite3.Connection) -> None:
    """The fixed order from the product specification. No learned weights."""
    links = dict(
        out.execute(
            "SELECT signal_id, count(*) FROM link WHERE status = 'ACTIVE' AND incidents > 0 GROUP BY 1"
        ).fetchall()
    )
    rows = out.execute(
        "SELECT id, state, severity, known_when_flagged, peak_log10_e, publicity_share FROM signal"
    )
    order = {"FLAGGED": 0, "WATCH": 1, "ABSTAINED": 2}
    ranked = sorted(
        rows.fetchall(),
        key=lambda r: (
            order[r[1]],
            SEVERITY.index(r[2]),
            r[3] != "[]",
            -min(links.get(r[0], 0), 1),
            -r[4],
            r[5],
            r[0],
        ),
    )
    out.executemany(
        "UPDATE signal SET position = ? WHERE id = ?", [(i, r[0]) for i, r in enumerate(ranked, 1)]
    )


def _meta(config: Config, out: sqlite3.Connection) -> None:
    registry = SnapshotRegistry(config)
    names = [s.name for s in SOURCES] + [source_name(p) for p in PERIODS]
    snapshots = {name: asdict(registry.latest_ok(name)) for name in names}
    values = {
        "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "code": code_version(),
        "config_sha256": config.digest,
        "settings": config.statistics.model_dump(mode="json"),
        "snapshots": snapshots,
        "taxonomy": LATEST_TAXONOMY,
        "replay_mode": "RECONSTRUCTED",
    }
    _insert(out, "meta", [(k, json.dumps(v)) for k, v in values.items()])


def _day(value: date | None) -> str | None:
    return value.isoformat() if value else None
