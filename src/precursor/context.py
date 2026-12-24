"""What else could explain a count: similar vehicles, and complaints prompted by publicity."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date

import duckdb
import yaml

from precursor.config import ROOT
from precursor.corpus import STUDY, scope_params
from precursor.signatures import Mechanism
from precursor.stats.panel import Cohort


@dataclass(frozen=True)
class PublicEvent:
    kind: str  # recall or investigation
    number: str
    day: date


@dataclass(frozen=True)
class Publicity:
    """How many of the reports behind a flag arrived once the failure was widely known."""

    event: PublicEvent
    after: int
    reports: int

    @property
    def share(self) -> float:
        return self.after / self.reports if self.reports else 0.0


@dataclass(frozen=True)
class Peers:
    """The same failure in other models of the same model years, up to the same month."""

    complaints: int
    reports: int
    models: int  # models with at least one report
    higher: tuple[
        tuple[str, str], ...
    ]  # models with enough reports and a larger share than this one


def known_events(con: duckdb.DuckDBPyConnection, mechanism_id: str) -> list[PublicEvent]:
    listed = yaml.safe_load((ROOT / "refs" / "publicity.yaml").read_text())
    events = []
    for entry in listed.get(mechanism_id, []):
        row = con.execute(
            "SELECT min(visible_from) FROM recall WHERE campaign = ?", [entry["recall"]]
        ).fetchone()
        if row is None or row[0] is None:
            raise ValueError(f"publicity.yaml names recall {entry['recall']}, which is not stored")
        events.append(PublicEvent("recall", entry["recall"], row[0]))
    return events


def measure_publicity(
    con: duckdb.DuckDBPyConnection,
    events: Collection[PublicEvent],
    keys: list[str],
    cohort: Cohort,
    until: str,
) -> Publicity | None:
    """The share of the cohort's reports, up to a month, that came on or after the first event."""
    if not events:
        return None
    first = min(events, key=lambda e: (e.day, e.number))
    row = con.execute(
        """SELECT count(*), count(*) FILTER (visible_from >= ?) FROM incident
        WHERE incident_key IN (SELECT unnest(?)) AND model_year BETWEEN ? AND ?
          AND strftime(visible_from, '%Y-%m') <= ?""",
        [first.day, keys, cohort.first_year, cohort.last_year, until],
    ).fetchone()
    assert row is not None  # noqa: S101
    return Publicity(first, row[1], row[0])


def compare_with_peers(
    con: duckdb.DuckDBPyConnection,
    mechanism: Mechanism,
    counted: Collection[str],
    cohort: Cohort,
    until: str,
    minimum: int,
) -> Peers:
    rows = con.execute(
        f"""SELECT make, family, count(*) AS complaints,
          count(*) FILTER (incident_key IN (SELECT unnest($keys))) AS reports
        FROM incident WHERE {STUDY} AND model_year BETWEEN $first AND $last
          AND strftime(visible_from, '%Y-%m') <= $until GROUP BY 1, 2 ORDER BY 1, 2""",
        {
            **scope_params(mechanism),
            "keys": sorted(counted),
            "first": cohort.first_year,
            "last": cohort.last_year,
            "until": until,
        },
    ).fetchall()
    own = next((r for r in rows if (r[0], r[1]) == (cohort.make, cohort.family)), (0, 0, 1, 0))
    others = [r for r in rows if (r[0], r[1]) != (cohort.make, cohort.family)]
    return Peers(
        complaints=sum(r[2] for r in others),
        reports=sum(r[3] for r in others),
        models=sum(r[3] > 0 for r in others),
        higher=tuple(
            (make, family) for make, family, complaints, reports in others
            if reports >= minimum and reports * own[2] > own[3] * complaints
        ),
    )  # fmt: skip
