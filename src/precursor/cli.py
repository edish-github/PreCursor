"""Command line. Each command does one step and writes a run record."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import typer
import uvicorn

from precursor.adapters import bulletins
from precursor.adapters.nhtsa import SOURCES, SnapshotRegistry, fetch
from precursor.api.app import create_app
from precursor.bench import run_benchmark
from precursor.config import load_config
from precursor.corpus import connect, selected_by_year
from precursor.filings import fetch_filing, listed_filings
from precursor.labels import folder, score, write_sheet
from precursor.ledger.build import build_ledger
from precursor.reader import watched
from precursor.reader.attack import run_attacks
from precursor.reader.run import (
    Stage,
    candidates,
    client_for,
    fully_read,
    load_readings,
    run_stage,
    unread,
)
from precursor.release.build import build_release, results_path
from precursor.release.search import build_search, search_folder
from precursor.release.watchlist import load_watchlist
from precursor.runs import record_run
from precursor.signatures import load_mechanisms
from precursor.stats.run import run_stats, stats_path
from precursor.verify import verify as verify_results

app = typer.Typer(no_args_is_help=True, add_completion=False, pretty_exceptions_enable=False)


@app.callback()
def main() -> None:
    """Precursor pipeline."""


@app.command()
def ingest() -> None:
    """Download the official NHTSA files and register them as snapshots."""
    config = load_config()
    registry = SnapshotRegistry(config)
    names = [s.name for s in SOURCES] + [bulletins.source_name(p) for p in bulletins.PERIODS]
    with record_run(config, "ingest", sources=names) as run:
        with ThreadPoolExecutor(len(names)) as pool:
            jobs = [pool.submit(fetch, config, s, registry) for s in SOURCES]
            jobs += [
                pool.submit(bulletins.fetch_period, config, p, registry) for p in bulletins.PERIODS
            ]
        for snapshot in (j.result() for j in jobs):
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
        for name, listed in listed_filings().items():
            fetch_filing(config, name, listed)
            run["metrics"][name] = {"sha256": listed.file_sha256}
            typer.echo(f"{name}  {listed.file_sha256[:12]}  OK")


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


@app.command(name="filter")
def filter_report(mechanism_id: str) -> None:
    """Show how many complaints the mechanism's filter selects each year."""
    config = load_config()
    mechanism = load_mechanisms()[mechanism_id]
    with record_run(config, "filter", mechanism=mechanism_id) as run, connect(config) as con:
        run["metrics"]["years"] = rows = selected_by_year(con, mechanism)
        for row in rows:
            share = row["selected"] / row["complaints"]
            typer.echo(
                f"{row['year']}  {row['complaints']:>8,}  {row['selected']:>8,}  {share:6.1%}"
            )


@app.command()
def read(
    mechanism_id: str,
    stage: Stage,
    replay: bool = typer.Option(False, help="Use stored replies only; never call a model."),
) -> None:
    """Have the AI read complaints, one stage at a time. Safe to stop and run again."""
    config = load_config()
    mechanism = load_mechanisms()[mechanism_id]
    client = client_for(config, replay=replay)
    with record_run(config, "read", mechanism=mechanism_id, stage=stage, replay=replay) as run:
        run["metrics"] = run_stage(config, client, mechanism, stage, typer.echo)
        typer.echo(json.dumps(run["metrics"], indent=1))
    if run["metrics"]["stopped"]:
        raise typer.Exit(1)  # so a chained command does not go on with a half-read set


@app.command()
def read_watched(
    pattern: list[str] = typer.Argument(None),  # noqa: B008
    replay: bool = typer.Option(False, help="Use stored replies only; never call a model."),
) -> None:
    """Have the AI read the reports behind watched problems, as an opinion beside a person's."""
    config = load_config()
    client = client_for(config, replay=replay)
    listed = {p.id: p for p in load_watchlist().patterns}
    for name in pattern or listed:
        with record_run(config, "read_watched", pattern=name, replay=replay) as run:
            run["metrics"] = watched.read_watched(
                config, client, search_folder(config), listed[name], typer.echo
            )
            typer.echo(f"{name}: {json.dumps(run['metrics'])}")
        if run["metrics"]["stopped"]:
            raise typer.Exit(1)


@app.command()
def attack_test(mechanism_id: str) -> None:
    """Add hostile instructions to real complaints and check that no answer changes."""
    config = load_config()
    mechanism = load_mechanisms()[mechanism_id]
    with record_run(config, "attack_test", mechanism=mechanism_id) as run:
        run["metrics"] = run_attacks(config, client_for(config, replay=False), mechanism)
        typer.echo(json.dumps(run["metrics"], indent=1))


@app.command()
def stats(mechanism_id: str) -> None:
    """Test every vehicle cohort for the mechanism, keywords and every component code."""
    config = load_config()
    mechanism = load_mechanisms()[mechanism_id]
    if not fully_read(config, mechanism):
        typer.echo("Not every candidate has been read, so results would be misleading.", err=True)
        raise typer.Exit(1)
    with record_run(config, "stats", mechanism=mechanism_id) as run:
        run["metrics"] = run_stats(config, mechanism)
        typer.echo("source                                     cohorts  models  later recalled")
        for row in run["metrics"]["flagged"][:25]:
            typer.echo(
                f"{row['source'][:42]:42} {row['cohorts']:7} {row['models']:7}"
                f" {row['later_recalled']:7}"
            )


@app.command()
def label_sheet(mechanism_id: str) -> None:
    """Write 150 complaints to label by hand. Refuses to replace a sheet already made."""
    config = load_config()
    mechanism = load_mechanisms()[mechanism_id]
    if (folder(config, mechanism) / "sheet.csv").exists():
        typer.echo("A sheet already exists. Labels belong to that draw.", err=True)
        raise typer.Exit(1)
    # The groups come from the first reading alone, so labels can exist before the final answers do.
    first = load_readings(config, mechanism, Stage.SCREEN)
    if unread(first, candidates(config, mechanism)):
        typer.echo("Finish the screen stage first, or the groups would be incomplete.", err=True)
        raise typer.Exit(1)
    typer.echo(str(write_sheet(config, mechanism)))


@app.command()
def score_labels(mechanism_id: str, person: list[Path] | None = None) -> None:
    """Score keywords and each AI step against the labels in answers.csv."""
    config = load_config()
    mechanism = load_mechanisms()[mechanism_id]
    with record_run(config, "score_labels", mechanism=mechanism_id) as run:
        run["metrics"] = score(config, mechanism, person or [])
        typer.echo(json.dumps(run["metrics"], indent=1))


@app.command()
def bench() -> None:
    """Test and score every benchmark case that has been fully read."""
    config = load_config()
    with record_run(config, "bench") as run:
        run["metrics"]["cases"] = rows = run_benchmark(config)
        for row in rows:
            line = f"{row['action_number']}  {row['title'][:48]:48}  {row['status']}"
            if row["status"] == "RUN":
                for name in ("ai", "codes", "words"):
                    line += f"  {name} {row[name]['result']} {row[name]['months_ahead']}"
                line += f"  {row['against_codes']}  others {row['other_models_flagged']}"
            typer.echo(line)


@app.command()
def serve(port: int = 8000) -> None:
    """Start the app on this computer. Decisions made here are kept in data/decisions.sqlite."""
    config = load_config()
    if not results_path(config).exists():
        typer.echo("There is no results file yet. Run `precursor release` first.", err=True)
        raise typer.Exit(1)
    application = create_app(results_path(config), config.data / "decisions.sqlite")
    uvicorn.run(application, host="127.0.0.1", port=port)


@app.command()
def verify() -> None:
    """Rebuild every published result from stored replies and compare. Never calls a model."""
    config = load_config()
    ready = [m for m in load_mechanisms().values() if stats_path(config, m).exists()]
    with record_run(config, "verify", mechanisms=[m.id for m in ready]) as run:
        failed = 0
        for check in verify_results(config, ready):
            typer.echo(
                f"{'same     ' if check.passed else 'DIFFERENT'}  {check.name}: {check.detail}"
            )
            failed += not check.passed
        run["metrics"]["failed"] = failed
    if failed:
        raise typer.Exit(1)


@app.command()
def release() -> None:
    """Build the read-only results file for every mechanism that has been read and tested."""
    config = load_config()
    ready = [m for m in load_mechanisms().values() if stats_path(config, m).exists()]
    with record_run(config, "release", mechanisms=[m.id for m in ready]) as run:
        # Separate processes and separate output files, so they can run together.
        with ThreadPoolExecutor(2) as pool:
            packed = pool.submit(build_search, config)
            run["metrics"] = build_release(config, ready) | {"search": packed.result()}
        typer.echo(json.dumps(run["metrics"], indent=1))
