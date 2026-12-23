"""Command line. Each command does one step and writes a run record."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import typer

from precursor.adapters.nhtsa import SOURCES, SnapshotRegistry, fetch
from precursor.config import load_config
from precursor.ledger.build import build_ledger
from precursor.runs import record_run

app = typer.Typer(no_args_is_help=True, add_completion=False, pretty_exceptions_enable=False)


@app.callback()
def main() -> None:
    """Precursor pipeline."""


@app.command()
def ingest() -> None:
    """Download the official NHTSA files and register them as snapshots."""
    config = load_config()
    registry = SnapshotRegistry(config)
    with record_run(config, "ingest", sources=[s.name for s in SOURCES]) as run:
        with ThreadPoolExecutor(len(SOURCES)) as pool:
            snapshots = list(pool.map(lambda s: fetch(config, s, registry), SOURCES))
        for snapshot in snapshots:
            registry.add(snapshot)
            run["metrics"][snapshot.source] = {
                "sha256": snapshot.sha256,
                "bytes": snapshot.byte_size,
                "status": snapshot.status,
            }
            typer.echo(
                f"{snapshot.source:14} {snapshot.byte_size / 1e6:8.1f} MB  "
                f"{snapshot.sha256[:12]}  {snapshot.status}"
                + (f"  {snapshot.quarantine_reason}" if snapshot.quarantine_reason else "")
            )


@app.command()
def build() -> None:
    """Build the evidence ledger from the latest good snapshots."""
    config = load_config()
    with record_run(config, "build") as run:
        run["metrics"] = build_ledger(config)
        for name, report in run["metrics"]["files"].items():
            typer.echo(f"{name:14} {report}")
        for table, count in run["metrics"]["tables"].items():
            typer.echo(f"{table:16} {count:>10,}  {run['metrics']['digest'][table][:12]}")
