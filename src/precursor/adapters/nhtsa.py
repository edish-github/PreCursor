"""NHTSA flat files: what each one contains, how to fetch it, and how to read it safely."""

from __future__ import annotations

import json
import re
import zipfile
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

import httpx

from precursor.config import Config
from precursor.store import ObjectStore

CMPL_FIELDS = (
    "cmplid odino mfr_name maketxt modeltxt yeartxt crash faildate fire injured deaths compdesc "
    "city state vin datea ldate miles occurences cdescr cmpl_type police_rpt_yn purch_dt "
    "orig_owner_yn anti_brakes_yn cruise_cont_yn num_cyls drive_train fuel_sys fuel_type "
    "trans_type veh_speed dot tire_size loc_of_tire tire_fail_type orig_equip_yn manuf_dt "
    "seat_type restraint_type dealer_name dealer_tel dealer_city dealer_state dealer_zip "
    "prod_type repaired_yn medical_attn vehicles_towed_yn state_of_incident vehicle_operator"
).split()
INV_FIELDS = (
    "nhtsa_action_number make model year compname mfr_name odate cdate campno subject summary"
).split()
RCL_FIELDS = (
    "record_id campno maketxt modeltxt yeartxt mfgcampno compname mfgname bgman endman rcltypecd "
    "potaff odate influenced_by mfgtxt rcdate datea rpno fmvss desc_defect conequence_defect "
    "corrective_action notes rcl_cmpt_id mfr_comp_name mfr_comp_desc mfr_comp_ptno do_not_drive "
    "park_outside"
).split()


@dataclass(frozen=True)
class Source:
    name: str
    folder: str
    archive: str
    dictionary: str
    fields: tuple[str, ...]


SOURCES = (
    Source("cmpl", "cmpl", "FLAT_CMPL.zip", "CMPL.txt", tuple(CMPL_FIELDS)),
    Source("inv", "inv", "FLAT_INV.zip", "INV.txt", tuple(INV_FIELDS)),
    Source("rcl_pre_2010", "rcl", "FLAT_RCL_PRE_2010.zip", "RCL.txt", tuple(RCL_FIELDS)),
    Source("rcl_post_2010", "rcl", "FLAT_RCL_POST_2010.zip", "RCL.txt", tuple(RCL_FIELDS)),
)


@dataclass(frozen=True)
class Snapshot:
    source: str
    url: str
    observed_at: str
    sha256: str
    byte_size: int
    dictionary_sha256: str
    status: str  # OK or QUARANTINED
    quarantine_reason: str | None


_FIELD_LINE = re.compile(
    r"^\s*(\d{1,2})\s+([A-Z][A-Z0-9_ /]*?)\s+(?:CHAR|NUMBER)\s*\(\s*\d+\s*\)", re.MULTILINE
)


def dictionary_fields(text: str) -> tuple[str, ...]:
    """Field names from an official dictionary, in order, normalized to snake_case."""
    found: dict[int, str] = {}
    for number, name in _FIELD_LINE.findall(text):
        found.setdefault(int(number), re.sub(r"[^a-z0-9]+", "_", name.strip().lower()))
    if sorted(found) != list(range(1, len(found) + 1)):
        raise ValueError(f"dictionary field numbers are not contiguous: {sorted(found)}")
    return tuple(found[i] for i in sorted(found))


def check_dictionary(source: Source, text: str) -> str | None:
    """None when the dictionary matches what the parser expects, otherwise the reason."""
    try:
        published = dictionary_fields(text)
    except ValueError as error:
        return f"SCHEMA_MISMATCH: {error}"
    if published != source.fields:
        changed = [p for p in published if p not in source.fields]
        missing = [f for f in source.fields if f not in published]
        return (
            f"SCHEMA_MISMATCH: {len(published)} fields published, {len(source.fields)} expected; "
            f"new={changed} missing={missing}"
        )
    return None


class SnapshotRegistry:
    """Append-only list of every file we have fetched."""

    def __init__(self, config: Config) -> None:
        self.path = config.data / "snapshots.jsonl"
        self.store = ObjectStore(config.data / "objects")

    def all(self) -> list[Snapshot]:
        if not self.path.exists():
            return []
        return [Snapshot(**json.loads(line)) for line in self.path.read_text().splitlines()]

    def latest_ok(self, source: str) -> Snapshot:
        usable = [s for s in self.all() if s.source == source and s.status == "OK"]
        if not usable:
            raise LookupError(f"no usable snapshot of {source}; run `precursor ingest`")
        return usable[-1]

    def add(self, snapshot: Snapshot) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a") as f:
            f.write(json.dumps(asdict(snapshot), sort_keys=True) + "\n")


def fetch(config: Config, source: Source, registry: SnapshotRegistry) -> Snapshot:
    base = f"{config.sources.base_url}/{source.folder}"
    with httpx.Client(timeout=config.sources.timeout_seconds, follow_redirects=True) as client:
        dictionary = client.get(f"{base}/{source.dictionary}").raise_for_status().content
        with client.stream("GET", f"{base}/{source.archive}") as response:
            response.raise_for_status()
            sha256, size = registry.store.put(response.iter_bytes(1 << 20))
    dictionary_sha256, _ = registry.store.put([dictionary])
    reason = check_dictionary(source, dictionary.decode("utf-8", errors="replace"))
    return Snapshot(
        source=source.name,
        url=f"{base}/{source.archive}",
        observed_at=datetime.now(UTC).isoformat(timespec="seconds"),
        sha256=sha256,
        byte_size=size,
        dictionary_sha256=dictionary_sha256,
        status="QUARANTINED" if reason else "OK",
        quarantine_reason=reason,
    )


@dataclass
class ReadReport:
    lines: int = 0
    good: int = 0
    blank: int = 0
    malformed: int = 0


def read_lines(archive: Path, field_count: int, report: ReadReport) -> Iterator[tuple[int, bytes]]:
    """Yield (line number, line) for every line. Callers decide what to do with bad ones."""
    with zipfile.ZipFile(archive) as z:
        (member,) = z.namelist()
        with z.open(member) as f:
            for number, raw in enumerate(f, start=1):
                line = raw.rstrip(b"\r\n")
                report.lines += 1
                if not line.strip():
                    report.blank += 1
                elif line.count(b"\t") + 1 == field_count:
                    report.good += 1
                else:
                    report.malformed += 1
                yield number, line
