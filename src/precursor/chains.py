"""Links between failures: what owners report together, in what order, and what documents explain.

Co-reported is not causal. A link is kept only when enough separate complaints support it, and
links that fall short are listed as rejected instead of disappearing.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date

import duckdb
import yaml

from precursor.config import ROOT, Config
from precursor.filings import listed_filings, load_filing
from precursor.reader.detail import NONE, Detail
from precursor.signatures import load_taxonomy
from precursor.stats.panel import Cohort


@dataclass(frozen=True)
class Document:
    kind: str
    number: str
    visible_from: date | None  # None when nobody knows, which keeps it out of past views
    quote: str
    page: int | None = None
    start: int | None = None
    stop: int | None = None
    title: str = ""
    covers_vehicle: bool = False  # whether the document is about the signal's own vehicle


@dataclass(frozen=True)
class Link:
    type: str  # CO_REPORTED, REPORTED_SEQUENCE or MECHANISTIC_EXPLANATION
    source: str
    target: str
    incidents: tuple[str, ...]
    status: str  # ACTIVE or REJECTED_UNSUPPORTED
    document: Document | None = None


def reported_links(anchor: str, details: Iterable[Detail], minimum: int) -> list[Link]:
    """Links between the mechanism's own function and everything else its complaints report."""
    together: Mapping[str, set[str]] = defaultdict(set)
    ordered: Mapping[tuple[str, str], set[str]] = defaultdict(set)
    for detail in details:
        failed = {m.value.split(":")[0] for m in detail.marks if m.kind == "FAILURE"}
        for other in failed - {anchor, NONE}:
            together[other].add(detail.incident_key)
        for mark in detail.marks:
            if mark.kind == "ORDER":
                first, second = mark.value.split(">")
                # Both ends must also be quoted as failures in the same complaint.
                if first != second and {first, second} <= failed - {NONE}:
                    ordered[(first, second)].add(detail.incident_key)

    def link(kind: str, source: str, target: str, keys: set[str]) -> Link:
        status = "ACTIVE" if len(keys) >= minimum else "REJECTED_UNSUPPORTED"
        return Link(kind, source, target, tuple(sorted(keys)), status)

    links = [link("CO_REPORTED", anchor, other, keys) for other, keys in together.items()]
    links += [
        link("REPORTED_SEQUENCE", first, second, keys)
        for (first, second), keys in ordered.items()
        if anchor in (first, second)
    ]
    return sorted(links, key=lambda x: (x.type, -len(x.incidents), x.source, x.target))


@dataclass(frozen=True)
class Join:
    """Two failures, and the words that choose which complaints are read for both."""

    failures: tuple[str, str]  # each is function:mode
    all_of: tuple[str, ...]


def load_join(mechanism_id: str) -> Join | None:
    entry = yaml.safe_load((ROOT / "config" / "joins.yaml").read_text()).get(mechanism_id)
    if entry is None:
        return None
    first, second = entry["failures"]
    taxonomy = load_taxonomy()
    for failure in (first, second):
        function, mode = failure.split(":")
        if function not in taxonomy.ids("FUNCTION") or mode not in taxonomy.ids("MODE"):
            raise ValueError(f"joins.yaml names an unknown failure for {mechanism_id}")
    return Join((first, second), tuple(entry["all_of"]))


def reports_both(detail: Detail, join: Join) -> bool:
    return set(join.failures) <= {m.value for m in detail.marks if m.kind == "FAILURE"}


def explained_links(
    config: Config, con: duckdb.DuckDBPyConnection, mechanism_id: str
) -> list[Link]:
    """Links stated in official documents. Every quote must be in the stored text."""
    listed = yaml.safe_load((ROOT / "refs" / "explanations.yaml").read_text())
    links = []
    for entry in listed.get(mechanism_id, []):
        if "filing" in entry:
            filing = load_filing(config, entry["filing"])
            page, start, stop = filing.find(entry["quote"])
            document = Document(
                filing.listed.kind, filing.id, filing.listed.visible_from, entry["quote"],
                page, start, stop, filing.listed.title,
            )  # fmt: skip
        else:
            document = _recall_quote(con, entry["recall"], entry["quote"])
        links.append(
            Link(
                "MECHANISTIC_EXPLANATION", entry["source"], entry["target"], (), "ACTIVE", document
            )
        )
    return links


def for_vehicle(links: Iterable[Link], cohort: Cohort, recalls: Collection[str]) -> list[Link]:
    """The same links, marking documents about this cohort: its own recalls, and filings on it."""
    about = set(recalls) | {
        name
        for name, listed in listed_filings().items()
        for v in listed.covers
        if (v.make, v.family) == (cohort.make, cohort.family)
        and v.model_years[0] <= cohort.last_year
        and cohort.first_year <= v.model_years[1]
    }
    return [
        replace(x, document=replace(x.document, covers_vehicle=x.document.number in about))
        if x.document else x
        for x in links
    ]  # fmt: skip


def _recall_quote(con: duckdb.DuckDBPyConnection, campaign: str, quote: str) -> Document:
    row = con.execute(
        "SELECT min(visible_from), bool_and(contains(concat_ws(' ', defect, consequence), ?))"
        " FROM recall WHERE campaign = ?",
        [quote, campaign],
    ).fetchone()
    if row is None or not row[1]:
        raise ValueError(f"the explanation quote is not in recall {campaign}")
    return Document("RECALL_RECORD", campaign, row[0], quote, title=f"Recall {campaign}")
