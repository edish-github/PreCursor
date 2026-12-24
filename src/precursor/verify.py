"""Rebuild every result from stored replies and compare it with what was published.

Nothing here can call a model. Work happens in a temporary folder, so a failed check never
damages the stored results.
"""

from __future__ import annotations

import hashlib
import shutil
import sqlite3
import tempfile
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import duckdb

from precursor.bench import labels_for
from precursor.config import Config
from precursor.corpus import connect, scope_params
from precursor.reader.decide import counted_incidents
from precursor.reader.run import (
    Stage,
    client_for,
    load_decisions,
    readings_path,
    run_stage,
)
from precursor.reader.watched import STAGE, pack_opinions, question, read_watched
from precursor.release.build import build_release, results_path
from precursor.release.search import build_search, search_folder
from precursor.release.watchlist import load_watchlist
from precursor.signatures import Mechanism
from precursor.stats.recheck import recheck
from precursor.stats.run import run_stats, stats_path

# Differ on every build by design.
VOLATILE = ("built_at", "code")
TOLERANCE = 1e-9


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    detail: str


def verify(config: Config, mechanisms: list[Mechanism]) -> Iterator[Check]:
    """Check each mechanism on its own, then the published file as a whole."""
    with _workspace(config) as copy, ThreadPoolExecutor(1) as beside:
        packed = beside.submit(build_search, copy)
        with ProcessPoolExecutor(3) as pool:
            for checks in pool.map(_verify_mechanism, *zip(*((config, copy, m) for m in mechanisms),
                                                          strict=True)):  # fmt: skip
                yield from checks
        build_release(copy, mechanisms)
        before, after = (content_digest(results_path(c)) for c in (config, copy))
        yield Check("published results", before == after, f"{before[:12]} and {after[:12]}")
        packed.result()
        _reread_opinions(config, copy)
        yield _same_files(search_folder(config), search_folder(copy))


def _reread_opinions(config: Config, copy: Config) -> None:
    """The second opinions come from the reports the rebuilt watchlist names, so it goes first."""
    folder = search_folder(copy)
    for pattern in load_watchlist().patterns:
        if readings_path(config, question(pattern), STAGE).exists():
            read_watched(copy, client_for(copy, replay=True), folder, pattern, lambda _: None)
    pack_opinions(copy, folder)


def _same_files(published: Path, rebuilt: Path) -> Check:
    names = sorted({f.name for folder in (published, rebuilt) for f in folder.glob("*")})
    wrong = [
        n for n in names
        if not (published / n).exists() or not (rebuilt / n).exists()
        or (published / n).read_bytes() != (rebuilt / n).read_bytes()
    ]  # fmt: skip
    detail = f"{len(names)} files" + (f", different: {', '.join(wrong)}" if wrong else "")
    return Check("word test and watchlist", not wrong, detail)


def _verify_mechanism(config: Config, copy: Config, mechanism: Mechanism) -> list[Check]:
    checks = []
    client = client_for(copy, replay=True)
    for stage in Stage:
        stored = readings_path(config, mechanism, stage)
        if stored.exists():
            run_stage(copy, client, mechanism, stage, lambda _: None)
            same = readings_path(copy, mechanism, stage).read_bytes() == stored.read_bytes()
            lines = stored.read_bytes().count(b"\n")
            name = f"{mechanism.id}: {stage} readings"
            checks.append(Check(name, same, f"{lines} rebuilt from stored replies"))
    run_stats(copy, mechanism, labels=labels_for(copy, mechanism))
    same = _tests(stats_path(config, mechanism)) == _tests(stats_path(copy, mechanism))
    checks.append(Check(f"{mechanism.id}: statistics", same, "every hypothesis and month"))
    checks.append(_second_method(config, mechanism))
    return checks


def _second_method(config: Config, mechanism: Mechanism) -> Check:
    """Flag dates from code that shares nothing with the main test."""
    counted = counted_incidents(load_decisions(config, mechanism))
    with connect(config) as ledger:
        ours = recheck(ledger, scope_params(mechanism), counted, config.statistics)
    with duckdb.connect(str(stats_path(config, mechanism)), read_only=True) as stats:
        stored = stats.execute(
            """SELECT make, family, first_year, last_year, alone_month, corrected_month,
              peak_log10_e FROM hypothesis WHERE source_kind = 'MECHANISM' AND reports > 0"""
        ).fetchall()
    wrong = [
        row for row in stored
        if (ours[row[:4]].alone, ours[row[:4]].corrected) != row[4:6]
        or abs(ours[row[:4]].peak_log10_e - row[6]) > TOLERANCE
    ]  # fmt: skip
    detail = f"{len(stored)} cohorts, {len(wrong)} different"
    return Check(f"{mechanism.id}: dates by a second method", not wrong, detail)


def _tests(path: Path) -> list[list[object]]:
    with duckdb.connect(str(path), read_only=True) as con:
        return [
            [list(r) for r in con.execute(f"SELECT * FROM {t} ORDER BY ALL").fetchall()]
            for t in ("hypothesis", "look", "calibration")
        ]


def content_digest(path: Path) -> str:
    """A hash of everything in a results file except when and by which commit it was built."""
    digest = hashlib.sha256()
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        tables = con.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND sql NOT LIKE '%VIRTUAL%'"
            " ORDER BY name"
        ).fetchall()
        for (table,) in tables:
            digest.update(table.encode())
            for row in con.execute(f"SELECT * FROM {table}"):
                if not (table == "meta" and row[0] in VOLATILE):
                    digest.update(repr(row).encode())
    finally:
        con.close()
    return digest.hexdigest()


@contextmanager
def _workspace(config: Config) -> Iterator[Config]:
    """The same inputs under a new folder: links to what is only read, copies of the plans."""
    with tempfile.TemporaryDirectory(prefix="precursor-verify-") as name:
        root = Path(name)
        (root / "work").mkdir()
        for shared in ("artifacts", "objects", "snapshots.jsonl", "work/ledger.duckdb"):
            (root / shared).symlink_to(config.data / shared)
        if (config.data / "labels").exists():
            (root / "labels").symlink_to(config.data / "labels")
        plans = config.data / "work" / "plans"
        if plans.exists():
            shutil.copytree(plans, root / "work" / "plans")
        yield config.model_copy(update={"data_dir": root})
