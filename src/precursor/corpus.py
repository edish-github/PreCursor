"""Read complaints out of the ledger: study windows, candidates and masked text."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date

import duckdb

from precursor.config import ROOT, Config
from precursor.masking import Masked, Masker
from precursor.signatures import Mechanism

STUDY = """prod_type = 'V' AND family IS NOT NULL AND visible_from BETWEEN $start AND $stop
  AND model_year BETWEEN $first_year AND $last_year"""


@dataclass(frozen=True)
class Complaint:
    incident_key: str
    text_sha256: str
    text: str
    make: str | None
    models: tuple[str, ...]
    year: int | None
    visible_from: date | None


def connect(config: Config) -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(config.ledger_path), read_only=True)


def scope_params(mechanism: Mechanism) -> dict[str, object]:
    scope = mechanism.scope
    return {
        "start": scope.visible_from,
        "stop": scope.visible_to,
        "first_year": scope.model_years[0],
        "last_year": scope.model_years[1],
    }


def narratives(
    con: duckdb.DuckDBPyConnection,
    mechanism: Mechanism,
    *,
    candidates: bool,
    limit: int = 0,
    seed: int = 0,
) -> Iterator[Complaint]:
    """In-scope narratives that pass the filter, or those that don't.

    With a limit, a random sample chosen by a hash of the complaint number alone.

    The filter is applied to the narrative text alone.
    """
    test = "" if candidates else "NOT"
    order = f"md5(incident_key || '{seed}')" if limit else "incident_key, version_no"
    rows = con.execute(
        f"""SELECT incident_key, text_sha256, text, make, model_raw, family, model_year,
          visible_from
        FROM narrative JOIN incident USING (incident_key)
        WHERE {STUDY} AND {test} regexp_matches(text, $pattern)
        ORDER BY {order} {f"LIMIT {int(limit)}" if limit else ""}""",
        {**scope_params(mechanism), "pattern": mechanism.filter.pattern},
    ).fetchall()
    for key, sha, text, make, model, family, year, visible in rows:
        yield Complaint(key, sha, text, make, tuple({model, family}), year, visible)


def selected_by_year(con: duckdb.DuckDBPyConnection, mechanism: Mechanism) -> list[dict[str, int]]:
    """How many in-scope complaints became public each year, and how many the filter selects."""
    rows = con.execute(
        f"""SELECT year(visible_from) AS year, count(DISTINCT incident_key),
          count(DISTINCT incident_key) FILTER (regexp_matches(text, $pattern))
        FROM incident LEFT JOIN narrative USING (incident_key) WHERE {STUDY}
        GROUP BY 1 ORDER BY 1""",
        {**scope_params(mechanism), "pattern": mechanism.filter.pattern},
    ).fetchall()
    return [{"year": y, "complaints": n, "selected": s} for y, n, s in rows]


def matching(
    con: duckdb.DuckDBPyConnection, mechanism: Mechanism, patterns: tuple[str, ...]
) -> list[Complaint]:
    """In-scope narratives that contain every pattern, whatever the mechanism's own filter says."""
    tests = " AND ".join(f"regexp_matches(text, $p{i})" for i in range(len(patterns)))
    keys = con.execute(
        f"SELECT DISTINCT incident_key FROM narrative JOIN incident USING (incident_key)"
        f" WHERE {STUDY} AND {tests}",
        {**scope_params(mechanism), **{f"p{i}": f"(?i){p}" for i, p in enumerate(patterns)}},
    ).fetchall()
    return by_key(con, [k for (k,) in keys])


def by_key(con: duckdb.DuckDBPyConnection, keys: list[str]) -> list[Complaint]:
    rows = con.execute(
        """SELECT incident_key, text_sha256, text, make, model_raw, family, model_year, visible_from
        FROM narrative JOIN incident USING (incident_key)
        WHERE incident_key IN (SELECT unnest(?)) ORDER BY incident_key, version_no""",
        [keys],
    ).fetchall()
    return [Complaint(k, s, t, m, tuple({r, f}), y, v) for k, s, t, m, r, f, y, v in rows]


def default_masker() -> Masker:
    names = (ROOT / "refs" / "distinctive_models.txt").read_text().splitlines()
    return Masker(distinctive_models=names)


def mask(masker: Masker, complaint: Complaint) -> Masked:
    return masker.mask(complaint.text, complaint.make, complaint.models, complaint.year)
