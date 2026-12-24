"""How often does the test flag a vehicle for a word that means nothing?"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import duckdb
import numpy as np
import yaml

from precursor.config import ROOT, Statistics
from precursor.corpus import STUDY, scope_params
from precursor.signatures import Mechanism
from precursor.stats.panel import Ints, Panel, evaluate, first_true


def placebo_words() -> list[str]:
    words: list[str] = yaml.safe_load((ROOT / "config" / "placebos.yaml").read_text())["words"]
    return words


def dispersion(panel: Panel, reports: Ints) -> dict[str, float | None]:
    """How far counts spread around the test's own assumption. 1.0 means exactly as assumed.

    The test treats complaints in the same month and model year as drawn at random. `monthly`
    rises when reports arrive in clumps. `overall` also rises when some vehicles simply differ,
    for example because more families drive them.
    """
    total = panel.counts.sum(axis=0)
    drawn = reports.sum(axis=0)
    share = panel.counts / np.maximum(total, 1)
    gap = reports - drawn * share
    variance = drawn * share * (1 - share) * (total - drawn) / np.maximum(total - 1, 1)
    if not (whole := float(variance.sum())):
        return {"monthly": None, "overall": None}
    return {
        "monthly": round(float((gap**2).sum()) / whole, 3),
        "overall": round(float((gap.sum(axis=2) ** 2).sum()) / whole, 3),
    }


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
        reports = panel.count(keys)
        evidence = evaluate(panel, reports, settings)
        flagged = []
        for i, cohort in enumerate(evidence.cohorts):
            month = first_true(evidence.corrected[i])
            if month is not None:
                count = int(evidence.reports[i, month])
                flagged.append(
                    {"cohort": cohort.id, "month": panel.month_label(month), "reports": count}
                )
        return {
            "word": words[index],
            "complaints": len(keys),
            "tested": int(evidence.registered.any(axis=1).sum()),
            "crossed_alone": int(evidence.alone.any(axis=1).sum()),
            "flagged": flagged,
            "dispersion": dispersion(panel, reports),
        }

    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(test, range(len(words))))
    return {
        "words": results,
        "tests": sum(r["tested"] for r in results),
        "crossed_alone": sum(r["crossed_alone"] for r in results),
        "flagged": sum(len(r["flagged"]) for r in results),
    }
