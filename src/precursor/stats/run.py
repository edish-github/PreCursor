"""Test one mechanism, the keyword baseline and every component code the same way."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Collection
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import duckdb
import yaml

from precursor.config import ROOT, Config
from precursor.corpus import STUDY, connect, narratives, scope_params
from precursor.reader.decide import counted_incidents
from precursor.reader.run import load_decisions
from precursor.recognition import for_cohort, load_matches
from precursor.signatures import Mechanism
from precursor.stats.calibrate import calibrate
from precursor.stats.counts import build_panel
from precursor.stats.panel import Evidence, Floats, Panel, evaluate, expected, first_true
from precursor.stats.placebo import run_placebos

SCHEMA = """
CREATE TABLE hypothesis(
  source_kind VARCHAR, source VARCHAR, cohort_id VARCHAR, make VARCHAR, family VARCHAR,
  first_year INTEGER, last_year INTEGER, registered_month VARCHAR, alone_month VARCHAR,
  corrected_month VARCHAR, reports_when_corrected INTEGER, complaints INTEGER, reports INTEGER,
  expected DOUBLE, peak_log10_e DOUBLE, later_recall VARCHAR, later_recall_date DATE);
CREATE TABLE look(
  source_kind VARCHAR, source VARCHAR, cohort_id VARCHAR, month VARCHAR, complaints INTEGER,
  reports INTEGER, log10_e DOUBLE, hypotheses INTEGER, alone BOOLEAN, corrected BOOLEAN);
CREATE TABLE calibration(source_kind VARCHAR, result JSON);
"""

CALIBRATION_RUNS = 200


def stats_path(config: Config, mechanism: Mechanism) -> Path:
    return config.data / "work" / "stats" / f"{mechanism.id}-v{mechanism.version}.duckdb"


def keyword_matches(con: duckdb.DuckDBPyConnection, mechanism: Mechanism) -> set[str]:
    """Plain word search. Without a keyword file, it is the filter's own words and nothing else."""
    path = ROOT / "config" / "baselines" / f"{mechanism.id}.yaml"
    listed = yaml.safe_load(path.read_text())["all_of"] if path.exists() else []
    patterns = [re.compile(p, re.IGNORECASE) for p in listed]
    return {
        c.incident_key for c in narratives(con, mechanism, candidates=True)
        if all(p.search(c.text) for p in patterns)
    }  # fmt: skip


def component_sets(
    con: duckdb.DuckDBPyConnection, mechanism: Mechanism, minimum: int
) -> dict[str, set[str]]:
    """Every NHTSA component label at every depth, so the baseline gets its best chance."""
    found: dict[str, set[str]] = defaultdict(set)
    rows = con.execute(
        f"SELECT incident_key, components FROM incident WHERE {STUDY} AND components IS NOT NULL",
        scope_params(mechanism),
    ).fetchall()
    for key, labels in rows:
        for label in labels:
            parts = [p.strip() for p in label.split(":")]
            for depth in range(1, len(parts) + 1):
                found[":".join(parts[:depth])].add(key)
    return {label: keys for label, keys in sorted(found.items()) if len(keys) >= minimum}


def run_stats(
    config: Config, mechanism: Mechanism, labels: Collection[str] | None = None
) -> dict[str, Any]:
    """Test the mechanism, the keywords and the component codes: all of them, or those given."""
    with connect(config) as con:
        panel = build_panel(con, scope_params(mechanism))
        codes = component_sets(con, mechanism, config.statistics.min_incidents)
        sources: list[tuple[str, str, set[str]]] = [
            ("KEYWORD", "keywords", keyword_matches(con, mechanism)),
            *(("COMPONENT", k, v) for k, v in codes.items() if labels is None or k in labels),
        ]
        if decisions := load_decisions(config, mechanism):
            counted = set(counted_incidents(decisions))
            sources.insert(0, ("MECHANISM", mechanism.id, counted))
        recalls = load_matches(con, mechanism.id)
        placebo = (
            None
            if mechanism.is_benchmark
            else run_placebos(con, mechanism, panel, config.statistics)
        )

    def test(source: tuple[str, str, set[str]]) -> tuple[list[Any], list[Any]]:
        reports = panel.count(source[2])
        evidence = evaluate(panel, reports, config.statistics)
        average = expected(panel, reports).sum(axis=2)
        kept = _later_recalls(evidence, panel, recalls)
        return _hypotheses(source, evidence, panel, kept, average), _looks(source, evidence, panel)

    path = stats_path(config, mechanism)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    with ThreadPoolExecutor(4) as pool, duckdb.connect(str(path)) as out:
        out.execute(SCHEMA)
        for hypotheses, looks in pool.map(test, sources):
            for table, rows in (("hypothesis", hypotheses), ("look", looks)):
                if rows:
                    unnest = ", ".join("unnest(?)" for _ in rows[0])
                    columns = [list(c) for c in zip(*rows, strict=True)]
                    out.execute(f"INSERT INTO {table} SELECT {unnest}", columns)
        kind, _, keys = sources[0]
        luck = calibrate(
            panel, panel.count(keys), config.statistics, runs=CALIBRATION_RUNS, seed=config.seed
        ) | {"placebo": placebo}
        out.execute("INSERT INTO calibration VALUES (?, ?)", [kind, json.dumps(luck)])
        return {
            "calibration": luck,
            "complaints": int(panel.counts.sum()),
            "sources": len(sources),
        } | _summary(out)


def _later_recalls(evidence: Evidence, panel: Panel, recalls: list[Any]) -> dict[int, Any]:
    """The first matching recall that became public after the corrected date."""
    found = {}
    for i, cohort in enumerate(evidence.cohorts):
        month = first_true(evidence.corrected[i])
        if month is not None:
            label = panel.month_label(month)
            later = [m for m in for_cohort(recalls, cohort) if f"{m.visible_from:%Y-%m}" > label]
            if later:
                found[i] = later[0]
    return found


def _hypotheses(
    source: tuple[str, str, set[str]],
    evidence: Evidence,
    panel: Panel,
    later: dict[int, Any],
    average: Floats,
) -> list[Any]:
    rows = []
    family = {f: i for i, f in enumerate(panel.families)}
    for i, c in enumerate(evidence.cohorts):
        registered = first_true(evidence.registered[i])
        if registered is None:
            continue
        alone = first_true(evidence.alone[i])
        corrected = first_true(evidence.corrected[i])
        months = [
            None if m is None else panel.month_label(m) for m in (registered, alone, corrected)
        ]
        recall = later.get(i)
        years = slice(c.first_year - panel.first_year, c.last_year - panel.first_year + 1)
        rows.append((
            *source[:2], c.id, c.make, c.family, c.first_year, c.last_year, *months,
            None if corrected is None else int(evidence.reports[i, corrected]),
            int(evidence.complaints[i, -1]), int(evidence.reports[i, -1]),
            float(average[family[(c.make, c.family)], years].sum()),
            float(evidence.log10_e[i].max()),
            recall.campaign if recall else None, recall.visible_from if recall else None,
        ))  # fmt: skip
    return rows


def _looks(source: tuple[str, str, set[str]], evidence: Evidence, panel: Panel) -> list[Any]:
    """Month-by-month evidence, kept for every cohort of the mechanism that has a report."""
    if source[0] == "COMPONENT":
        wanted = [i for i in range(len(evidence.cohorts)) if evidence.corrected[i].any()]
    else:
        wanted = [i for i in range(len(evidence.cohorts)) if evidence.reports[i, -1] > 0]
    counts = evidence.registered.sum(axis=0)
    return [
        (
            *source[:2], evidence.cohorts[i].id, panel.month_label(m),
            int(evidence.complaints[i, m]), int(evidence.reports[i, m]),
            float(evidence.log10_e[i, m]), int(counts[m]),
            bool(evidence.alone[i, m]),
            bool(evidence.corrected[i, m]),
        )
        for i in wanted
        for m in range(evidence.log10_e.shape[1])
        if evidence.registered[i, m]
    ]  # fmt: skip


def _summary(out: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    rows = out.execute("""
      SELECT source_kind, source, count(*) AS cohorts,
        count(DISTINCT make || family) AS models,
        count(DISTINCT make || family) FILTER (later_recall IS NOT NULL) AS recalled
      FROM hypothesis WHERE corrected_month IS NOT NULL
      GROUP BY ALL ORDER BY source_kind DESC, models DESC""").fetchall()
    return {
        "flagged": [
            {"kind": k, "source": s, "cohorts": c, "models": m, "later_recalled": r}
            for k, s, c, m, r in rows
        ]
    }
