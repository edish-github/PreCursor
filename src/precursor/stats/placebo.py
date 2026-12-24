"""How often does the test flag a vehicle for a word that means nothing?"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import duckdb
import yaml

from precursor.config import ROOT, Statistics
from precursor.corpus import STUDY, scope_params
from precursor.signatures import Mechanism
from precursor.stats.panel import Panel, evaluate, first_true


def placebo_words() -> list[str]:
    words: list[str] = yaml.safe_load((ROOT / "config" / "placebos.yaml").read_text())["words"]
    return words


def run_placebos(
    con: duckdb.DuckDBPyConnection, mechanism: Mechanism, panel: Panel, settings: Statistics
) -> dict[str, Any]:
    words = placebo_words()
    columns = ", ".join(f"bool_or(regexp_matches(text, '(?i)\\b{w}S?\\b'))" for w in words)
    rows = con.execute(
        f"SELECT incident_key, {columns} FROM incident JOIN narrative USING (incident_key)"
        f" WHERE {STUDY} GROUP BY 1",
        scope_params(mechanism),
    ).fetchall()

    def test(index: int) -> dict[str, Any]:
        keys = {row[0] for row in rows if row[index + 1]}
        evidence = evaluate(panel, panel.count(keys), settings)
        flagged = []
        for i, cohort in enumerate(evidence.cohorts):
            month = first_true(evidence.corrected[i])
            if month is not None:
                reports = int(evidence.reports[i, month])
                flagged.append(
                    {"cohort": cohort.id, "month": panel.month_label(month), "reports": reports}
                )
        return {
            "word": words[index],
            "complaints": len(keys),
            "tested": int(evidence.registered.any(axis=1).sum()),
            "crossed_alone": int(evidence.alone.any(axis=1).sum()),
            "flagged": flagged,
        }

    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(test, range(len(words))))
    return {
        "words": results,
        "tests": sum(r["tested"] for r in results),
        "crossed_alone": sum(r["crossed_alone"] for r in results),
        "flagged": sum(len(r["flagged"]) for r in results),
    }
