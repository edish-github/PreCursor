from __future__ import annotations

import gzip
import io
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path

import duckdb
import pytest

from precursor.adapters.bulletins import PERIODS, source_name
from precursor.adapters.nhtsa import SOURCES, Snapshot, SnapshotRegistry
from precursor.config import Config, load_config
from precursor.filings import listed_filings
from precursor.ledger.build import build_ledger

FIXTURES = Path(__file__).parent / "fixtures"


def register(config: Config, edit: Callable[[str, bytes], bytes] = lambda _, b: b) -> None:
    """Register the fixture files as if they had just been downloaded."""
    registry = SnapshotRegistry(config)
    for source in SOURCES:
        body = edit(source.name, gzip.decompress((FIXTURES / f"{source.name}.tsv.gz").read_bytes()))
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as z:
            z.writestr("data.txt", body)
        sha256, size = registry.store.put([buffer.getvalue()])
        registry.add(
            Snapshot(
                source.name, "fixture", "2026-12-23T00:00:00+00:00", sha256, size, "", "OK", None
            )
        )
    # The bulletin fixture stands in for the newest file. The older ones are empty.
    bulletins = gzip.decompress((FIXTURES / "bulletins.tsv.gz").read_bytes())
    for period in PERIODS:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as z:
            z.writestr("data.txt", bulletins if period == PERIODS[-1] else b"")
        sha256, size = registry.store.put([buffer.getvalue()])
        day = "2026-12-23T00:00:00+00:00"
        registry.add(Snapshot(source_name(period), "fixture", day, sha256, size, "", "OK", None))
    for name in listed_filings():
        registry.store.put([(FIXTURES / f"{name}.json").read_bytes()])


@pytest.fixture(scope="session")
def fixture_config(tmp_path_factory: pytest.TempPathFactory) -> Config:
    config = load_config().model_copy(update={"data_dir": tmp_path_factory.mktemp("data")})
    register(config)
    build_ledger(config)
    return config


@pytest.fixture(scope="session")
def ledger(fixture_config: Config) -> Iterator[duckdb.DuckDBPyConnection]:
    with duckdb.connect(str(fixture_config.ledger_path), read_only=True) as con:
        yield con
