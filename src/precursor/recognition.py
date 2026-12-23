"""Was this vehicle's problem already known on a given date, and was it recalled later?"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import duckdb
import yaml

from precursor.config import ROOT
from precursor.identity import load_aliases, model_family, squash
from precursor.stats.panel import Cohort


@dataclass(frozen=True)
class RecallMatch:
    campaign: str
    visible_from: date
    make: str
    family_key: str
    model_year: int
    quote: str


def load_matches(con: duckdb.DuckDBPyConnection, mechanism_id: str) -> list[RecallMatch]:
    """Vehicles covered by recalls that name the mechanism. Every quote must be in the record."""
    listed = yaml.safe_load((ROOT / "refs" / "recall_matches.yaml").read_text())
    entry = listed.get(mechanism_id, {"matches": {}, "rejected": {}})
    aliases = load_aliases()
    found = []
    for group in ("matches", "rejected"):
        for campaign, quote in entry[group].items():
            rows = con.execute(
                "SELECT make, model, model_year, visible_from, defect FROM recall"
                " WHERE campaign = ? AND model_year IS NOT NULL AND visible_from IS NOT NULL",
                [campaign],
            ).fetchall()
            if not rows or not all(quote in defect for *_, defect in rows):
                raise ValueError(f"the quote for recall {campaign} is not in the stored record")
            if group == "matches":
                found += [
                    RecallMatch(
                        campaign, day, make, squash(model_family(aliases, make, model)[0] or ""),
                        year, quote,
                    )
                    for make, model, year, day, _ in rows
                ]  # fmt: skip
    return found


def for_cohort(matches: list[RecallMatch], cohort: Cohort) -> list[RecallMatch]:
    """Matches sharing make, model family and at least one model year, earliest first."""
    key = squash(cohort.family)
    hits = [
        m for m in matches
        if m.make == cohort.make and m.family_key == key
        and cohort.first_year <= m.model_year <= cohort.last_year
    ]  # fmt: skip
    return sorted(hits, key=lambda m: (m.visible_from, m.campaign, m.model_year))
