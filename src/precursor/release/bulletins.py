"""Pack makers' notices for the vehicles that can be searched."""

from __future__ import annotations

import json
import lzma
import sqlite3
from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from functools import partial
from pathlib import Path
from typing import Any

from precursor.adapters.bulletins import PERIODS, Bulletin, read_period, source_name
from precursor.adapters.nhtsa import SnapshotRegistry
from precursor.config import Config
from precursor.corpus import connect
from precursor.masking import redact
from precursor.records import BLOCK

Vehicles = dict[tuple[str, str], tuple[str, str]]  # name in the files -> make and family


def pack_bulletins(config: Config, folder: Path, years: tuple[int, int]) -> dict[str, Any]:
    with connect(config) as con:
        rows = con.execute(
            "SELECT DISTINCT make_raw, model_raw, make, family FROM incident"
            " WHERE prod_type = 'V' AND family IS NOT NULL"
        ).fetchall()
    vehicles = {(make, model): (m, f) for make, model, m, f in rows}
    makes = sorted({make for make, _ in vehicles})
    registry = SnapshotRegistry(config)
    archives = [registry.store.path(registry.latest_ok(source_name(p)).sha256) for p in PERIODS]
    with ProcessPoolExecutor(len(archives)) as pool:
        parts = list(pool.map(partial(read_period, makes=makes, years=years), archives))
    return write_pack(folder / "bulletins.sqlite", [n for part in parts for n in part], vehicles)


def write_pack(path: Path, found: Iterable[Bulletin], vehicles: Vehicles) -> dict[str, Any]:
    notices = {n.number: n for n in found}  # a later file wins when a notice appears in two
    covered = {n.number: _families(n, vehicles) for n in notices.values()}
    # Notices for the same vehicle sit together, so one lookup opens few blocks.
    ordered = sorted(
        (n for n in notices.values() if covered[n.number]),
        key=lambda n: (min(covered[n.number]), n.number),
    )
    path.unlink(missing_ok=True)
    with closing(sqlite3.connect(path)) as out:
        out.execute(
            "CREATE TABLE vehicle(make TEXT, family TEXT, notices BLOB, PRIMARY KEY(make, family))"
            " WITHOUT ROWID"
        )
        out.execute("CREATE TABLE block(number INTEGER PRIMARY KEY, body BLOB)")
        listed: dict[tuple[str, str], list[Any]] = {}
        for i, n in enumerate(ordered):
            for vehicle, years in covered[n.number].items():
                listed.setdefault(vehicle, []).append([i, years])
        out.executemany(
            "INSERT INTO vehicle VALUES (?, ?, ?)",
            [(*v, _packed(entries)) for v, entries in sorted(listed.items())],
        )
        for start in range(0, len(ordered), BLOCK):
            entries = [
                [n.number, n.public_on.isoformat(), n.document, n.campaign, n.kind, redact(n.text)]
                for n in ordered[start : start + BLOCK]
            ]
            out.execute("INSERT INTO block VALUES (?, ?)", (start // BLOCK, _packed(entries)))
        out.commit()
        out.execute("VACUUM")
    return {"notices": len(ordered), "bytes": path.stat().st_size}


def _packed(entries: list[Any]) -> bytes:
    return lzma.compress(json.dumps(entries, ensure_ascii=False).encode())


def _families(notice: Bulletin, vehicles: Vehicles) -> dict[tuple[str, str], list[int]]:
    found: dict[tuple[str, str], set[int]] = {}
    for make, model, year in notice.covers:
        if vehicle := vehicles.get((make, model)):
            found.setdefault(vehicle, set()).add(year)
    return {v: sorted(y) for v, y in found.items()}
