"""Notices that vehicle makers send to dealers and owners, as NHTSA publishes them.

They show whether a maker already knows about a problem, and how it describes it. They are used
to look records up for a person, never in the statistics.
"""

from __future__ import annotations

import html
import re
import zipfile
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path

import httpx

from precursor.adapters.nhtsa import Snapshot, SnapshotRegistry
from precursor.config import Config

FOLDER = "tsbs"
DICTIONARY = "TSBS.txt"
PERIODS = ("2015-2019", "2020-2024", "2025-2026")
FIELDS = (
    "nhtsa_id_number", "replacement_service_bulletin_number", "date_added_to_file",
    "tsb_document_id", "mfr_communication_date", "mfr_internal_campaign_id_software_version",
    "communication_type", "make", "model", "model_year", "nhtsa_components",
    "mfr_component_system", "mfr_component_subsystem", "summary",
)  # fmt: skip
_FIELD_LINE = re.compile(r'^(\d{1,2})\s+"([^"]+)"\s+(?:CHAR|NUMBER|DATE)', re.MULTILINE)


@dataclass
class Bulletin:
    number: int
    public_on: date
    document: str
    campaign: str
    kind: str
    text: str
    covers: set[tuple[str, str, int]] = field(default_factory=set)  # make, model, model year


def source_name(period: str) -> str:
    return f"bulletins_{period.replace('-', '_')}"


def check_dictionary(text: str) -> str | None:
    """None when the published fields are the ones the parser expects."""
    found = tuple(re.sub(r"[^a-z0-9]+", "_", name.lower()) for _, name in _FIELD_LINE.findall(text))
    return None if found == FIELDS else f"SCHEMA_MISMATCH: published {found}"


def fetch_period(config: Config, period: str, registry: SnapshotRegistry) -> Snapshot:
    base = f"{config.sources.base_url}/{FOLDER}"
    archive = f"{base}/TSBS_RECEIVED_{period}.zip"
    with httpx.Client(timeout=config.sources.timeout_seconds, follow_redirects=True) as client:
        dictionary = client.get(f"{base}/{DICTIONARY}").raise_for_status().content
        with client.stream("GET", archive) as response:
            response.raise_for_status()
            sha256, size = registry.store.put(response.iter_bytes(1 << 20))
    dictionary_sha256, _ = registry.store.put([dictionary])
    reason = check_dictionary(dictionary.decode("utf-8", errors="replace"))
    return Snapshot(
        source=source_name(period),
        url=archive,
        observed_at=datetime.now(UTC).isoformat(timespec="seconds"),
        sha256=sha256,
        byte_size=size,
        dictionary_sha256=dictionary_sha256,
        status="QUARANTINED" if reason else "OK",
        quarantine_reason=reason,
    )


def read_period(archive: Path, makes: Collection[str], years: tuple[int, int]) -> list[Bulletin]:
    """One entry per notice. The file repeats a notice for every vehicle and part it covers."""
    wanted = {m.encode() for m in makes}
    allowed = {str(y).encode(): y for y in range(years[0], years[1] + 1)}
    found: dict[bytes, Bulletin] = {}
    with zipfile.ZipFile(archive) as z:
        (member,) = z.namelist()
        with z.open(member) as lines:
            for line in lines:
                row = line.rstrip(b"\r\n").split(b"\t")
                if len(row) != len(FIELDS) or row[7] not in wanted or row[9] not in allowed:
                    continue
                notice = found.get(row[0])
                if notice is None:
                    day = _day(row[2])
                    if day is None:
                        continue
                    notice = found[row[0]] = Bulletin(
                        int(row[0]), day, _text(row[3]), _text(row[5]), _text(row[6]),
                        _text(row[13]),
                    )  # fmt: skip
                notice.covers.add((_text(row[7]), _text(row[8]), allowed[row[9]]))
    return list(found.values())


def _day(raw: bytes) -> date | None:
    try:
        return datetime.strptime(raw.decode("ascii"), "%Y%m%d").date()
    except ValueError:
        return None


def _text(raw: bytes) -> str:
    try:
        decoded = raw.decode("utf-8")
    except UnicodeDecodeError:
        decoded = raw.decode("cp1252", errors="replace")
    return " ".join(html.unescape(decoded).split())
