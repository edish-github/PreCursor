"""Benchmark cases: which are eligible, which the seed picks, and how each one is scored.

The rules are in benchmark/protocol.md, which was committed before the draw.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date
from typing import Any

import duckdb

from precursor.config import Config
from precursor.corpus import connect
from precursor.identity import load_aliases, model_family
from precursor.reader.run import fully_read, load_decisions
from precursor.signatures import Mechanism, load_mechanisms
from precursor.stats.run import run_stats, stats_path

WINDOW_MONTHS = 36
MIN_COMPLAINTS = 100
MAX_MODEL_YEARS = 10
DRAWN = 12


@dataclass(frozen=True)
class Case:
    action_number: str
    opened: date
    subject: str
    vehicles: tuple[tuple[str, str], ...]  # make, family
    first_year: int
    last_year: int
    components: tuple[str, ...]
    campaigns: tuple[str, ...]
    complaints: int  # for the busiest named model, in the window

    @property
    def window(self) -> tuple[date, date]:
        """First and last visible day used: 36 whole months, ending before the opening month."""
        end = date(self.opened.year, self.opened.month, 1)
        months = end.year * 12 + end.month - 1 - WINDOW_MONTHS
        return date(months // 12, months % 12 + 1, 1), date.fromordinal(end.toordinal() - 1)


def eligible(config: Config) -> list[Case]:
    """Every case that meets rules 1 and 2, in draw order."""
    aliases = load_aliases()
    with connect(config) as con:
        rows = con.execute(
            """SELECT action_number, min(opened), min(subject), min(model_year), max(model_year),
              list(DISTINCT {'make': make, 'model': model}),
              list_sort(list_distinct(flatten(list(components)))),
              list_sort(list_distinct(flatten(list(campaigns))))
            FROM investigation WHERE action_number LIKE 'PE%' AND model_year IS NOT NULL
              AND make IS NOT NULL AND model IS NOT NULL
            GROUP BY action_number
            HAVING min(opened) BETWEEN DATE '2015-01-01' AND DATE '2025-12-31'"""
        ).fetchall()
        cases = []
        for number, opened, subject, first, last, vehicles, components, campaigns in rows:
            named = {(v["make"], model_family(aliases, v["make"], v["model"])[0]) for v in vehicles}
            case = Case(
                number, opened, " ".join((subject or "").split()),
                tuple(sorted((m, f) for m, f in named if f)),
                max(first, last - MAX_MODEL_YEARS + 1), last,
                tuple(components or ()), tuple(campaigns or ()), 0,
            )  # fmt: skip
            count = _busiest(con, case)
            if count >= MIN_COMPLAINTS:
                cases.append(Case(**{**case.__dict__, "complaints": count}))
    return sorted(cases, key=lambda c: _order(config.seed, c.action_number))


def _busiest(con: duckdb.DuckDBPyConnection, case: Case) -> int:
    start, stop = case.window
    counts = dict(
        ((make, family), n)
        for make, family, n in con.execute(
            """SELECT make, family, count(*) FROM incident
            WHERE prod_type = 'V' AND visible_from BETWEEN ? AND ? AND model_year BETWEEN ? AND ?
            GROUP BY ALL""",
            [start, stop, case.first_year, case.last_year],
        ).fetchall()
    )
    return max((counts.get(v, 0) for v in case.vehicles), default=0)


def _order(seed: int, action_number: str) -> str:
    return hashlib.sha256(f"{seed}|{action_number}".encode()).hexdigest()


def drawn(config: Config) -> list[tuple[Case, Mechanism]]:
    """The first twelve cases in draw order with the mechanism written for each."""
    mechanisms = load_mechanisms()
    pairs = []
    for case in eligible(config)[:DRAWN]:
        mechanism = mechanisms[f"bench-{case.action_number.lower()}"]
        scope = mechanism.scope
        if (scope.visible_from, scope.visible_to) != case.window or scope.model_years != (
            case.first_year,
            case.last_year,
        ):
            raise ValueError(f"the scope of {mechanism.id} does not follow the protocol")
        pairs.append((case, mechanism))
    return pairs


def labels_for(config: Config, mechanism: Mechanism) -> set[str] | None:
    """For a benchmark case, the codes NHTSA gave the investigation. Otherwise every code."""
    if not mechanism.is_benchmark:
        return None
    return next(_depths(c.components) for c, m in drawn(config) if m.id == mechanism.id)


def run_benchmark(config: Config) -> list[dict[str, Any]]:
    """Test every case whose complaints have all been read, then score the whole draw."""
    for case, mechanism in drawn(config):
        if fully_read(config, mechanism):
            run_stats(config, mechanism, labels=_depths(case.components))
        else:
            stats_path(config, mechanism).unlink(missing_ok=True)
    return scoreboard(config)


def scoreboard(config: Config) -> list[dict[str, Any]]:
    """Every drawn case, including misses and cases that were never run."""
    return [_score(config, case, mechanism) for case, mechanism in drawn(config)]


def _score(config: Config, case: Case, mechanism: Mechanism) -> dict[str, Any]:
    row: dict[str, Any] = {
        "action_number": case.action_number,
        "mechanism_id": mechanism.id,
        "subject": case.subject,
        "title": mechanism.title,
        "opened": case.opened.isoformat(),
        "vehicles": [" ".join(v) for v in case.vehicles],
        "model_years": [case.first_year, case.last_year],
        "labels": [" ".join(c.split()) for c in case.components],
        "campaigns": list(case.campaigns),
        "may_be_known_to_the_ai": True,
        "status": "NOT_RUN",
    }
    path = stats_path(config, mechanism)
    if not path.exists():
        return row
    decisions = load_decisions(config, mechanism).values()
    with duckdb.connect(str(path), read_only=True) as stats:
        results = {
            name: _first_flag(stats, kind, case)
            for name, kind in (("ai", "MECHANISM"), ("codes", "COMPONENT"), ("words", "KEYWORD"))
        }
        others = _other_models(stats, case)
    return row | results | {
        "status": "RUN",
        "read": len(decisions),
        "counted": sum(d.outcome == "COUNTED" for d in decisions),
        "against_codes": _compare(results["ai"], results["codes"]),
        "against_words": _compare(results["ai"], results["words"]),
        "other_models_flagged": others,
    }  # fmt: skip


def _first_flag(stats: duckdb.DuckDBPyConnection, kind: str, case: Case) -> dict[str, Any]:
    """The earliest flag on an investigated model whose years overlap the investigated ones."""
    rows = stats.execute(
        """SELECT corrected_month, alone_month, source, cohort_id, reports FROM hypothesis
        WHERE source_kind = ? AND first_year <= ? AND last_year >= ?
          AND list_contains(?, make || '|' || family)
        ORDER BY corrected_month NULLS LAST, alone_month NULLS LAST, last_year - first_year,
          cohort_id, source""",
        [kind, case.last_year, case.first_year, ["|".join(v) for v in case.vehicles]],
    ).fetchall()
    if not rows:
        return {"result": "MISS", "month": None, "months_ahead": None, "source": None,
                "cohort_id": None}  # fmt: skip
    corrected, alone, source, cohort_id, _ = rows[0]
    month = corrected or alone
    return {
        "result": "HIT" if corrected else "WEAK" if alone else "MISS",
        "month": month,
        "months_ahead": _months_ahead(month, case.opened) if month else None,
        "source": source if month else None,
        "cohort_id": cohort_id if month else None,
    }


def _other_models(stats: duckdb.DuckDBPyConnection, case: Case) -> dict[str, int]:
    """How many models outside the investigation each search also flagged."""
    counts = dict(
        stats.execute(
            """SELECT source_kind, count(DISTINCT make || '|' || family) FROM hypothesis
            WHERE corrected_month IS NOT NULL AND NOT list_contains(?, make || '|' || family)
            GROUP BY 1""",
            [["|".join(v) for v in case.vehicles]],
        ).fetchall()
    )
    kinds = {"ai": "MECHANISM", "codes": "COMPONENT", "words": "KEYWORD"}
    return {name: counts.get(kind, 0) for name, kind in kinds.items()}


def _compare(ours: dict[str, Any], theirs: dict[str, Any]) -> str:
    """Only corrected flags count. The earlier one wins and the same month is a tie."""
    a, b = (x["month"] if x["result"] == "HIT" else None for x in (ours, theirs))
    if a == b:
        return "TIE" if a else "BOTH_MISS"
    if b is None or (a is not None and a < b):
        return "AI_FIRST"
    return "BASELINE_FIRST"


def _months_ahead(month: str, opened: date) -> int:
    year, number = (int(x) for x in month.split("-"))
    return (opened.year - year) * 12 + opened.month - number


def _depths(labels: tuple[str, ...]) -> set[str]:
    """Each label and every broader label above it."""
    found = set()
    for label in labels:
        parts = [p.strip() for p in label.split(":")]
        found |= {":".join(parts[:n]) for n in range(1, len(parts) + 1)}
    return found
