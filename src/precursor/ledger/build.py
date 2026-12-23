"""Build the evidence ledger from registered snapshots.

The ledger is rebuilt whole into a new file and swapped in, so a failed build never leaves a
half-written ledger behind and the same snapshots always give the same content.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

import duckdb

from precursor.adapters.nhtsa import SOURCES, ReadReport, SnapshotRegistry, Source, read_lines
from precursor.config import Config
from precursor.identity import load_aliases, model_family, squash
from precursor.ledger.visibility import update_dates

IDENTITY_CHANGE = "DATE '2002-12-15'"  # before this, one ODI number could cover several vehicles
EARLIEST = "DATE '1949-01-01'"
TABLES = (
    "source_problem", "cmpl_row", "inv_row", "rcl_row", "incident", "narrative",
    "investigation", "recall", "data_quality",
)  # fmt: skip

CHANNELS = {
    "DIRECT_ONLINE": ("IVOQ", "MAVQ", "MIVQ"),
    "HOTLINE": ("EVOQ",),
    "PAPER": ("LETR", "MVOQ", "SVOQ", "VOQ"),
    "THIRD_PARTY": ("CAG", "CON", "INS"),
    "PROCESS_DERIVED": ("DP", "RP", "RC", "EWR"),
}


def build_ledger(config: Config) -> dict[str, Any]:
    registry = SnapshotRegistry(config)
    snapshots = {s.name: registry.latest_ok(s.name) for s in SOURCES}
    observed = min(date.fromisoformat(s.observed_at[:10]) for s in snapshots.values())
    config.ledger_path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(dir=config.ledger_path.parent) as tmp:
        target = Path(tmp) / "ledger.duckdb"
        with duckdb.connect(str(target)) as con:
            con.execute("SET preserve_insertion_order=true")
            con.execute(
                "CREATE TABLE source_problem"
                "(source VARCHAR, line_no BIGINT, issue VARCHAR, raw VARCHAR)"
            )
            metrics: dict[str, Any] = {"files": {}}
            for source in SOURCES:
                archive = registry.store.path(snapshots[source.name].sha256)
                metrics["files"][source.name] = _load(con, source, archive, Path(tmp))
            _merge_recalls(con)
            _typed_dates(con, observed)
            _incidents(con)
            _narratives(con, observed)
            _families(con)
            _events(con)
            con.execute(
                "CREATE TABLE snapshot_used AS SELECT unnest(?::JSON[]) AS snapshot",
                [[json.dumps(s.__dict__) for s in snapshots.values()]],
            )
            metrics["tables"] = {t: _count(con, t) for t in TABLES}
            metrics["digest"] = {t: _digest(con, t) for t in TABLES}
        os.replace(target, config.ledger_path)
    return metrics


def _count(con: duckdb.DuckDBPyConnection, table: str) -> int:
    row = con.execute(f"SELECT count(*) FROM {table}").fetchone()
    assert row is not None  # noqa: S101
    return int(row[0])


def _digest(con: duckdb.DuckDBPyConnection, table: str) -> str:
    """Order-independent content hash, so two builds can be compared."""
    row = con.execute(f"SELECT bit_xor(md5_number(t::VARCHAR)) FROM {table} t").fetchone()
    assert row is not None  # noqa: S101
    return f"{row[0] or 0:032x}"


def _load(
    con: duckdb.DuckDBPyConnection, source: Source, archive: Path, tmp: Path
) -> dict[str, int]:
    """Split good lines from bad ones, then load the good ones with a parser that must not fail."""
    report = ReadReport()
    clean = tmp / f"{source.name}.tsv"
    problems: list[tuple[str, int, str, str]] = []
    width = len(source.fields)
    with clean.open("wb") as out:
        for number, line in read_lines(archive, width, report):
            if line.count(b"\t") + 1 != width:
                issue = "MALFORMED_LINE" if line.strip() else "BLANK_LINE"
                problems.append((source.name, number, issue, line[:500].decode("latin-1")))
                continue
            try:
                line.decode("utf-8")
            except UnicodeDecodeError:
                problems.append((source.name, number, "NOT_UTF8", ""))
                line = line.decode("cp1252", errors="replace").encode()
            if b"\r" in line:
                problems.append((source.name, number, "CARRIAGE_RETURN_IN_TEXT", ""))
                line = line.replace(b"\r", b" ")
            out.write(b"%d\t%s\n" % (number, line))
    if problems:
        con.executemany("INSERT INTO source_problem VALUES (?, ?, ?, ?)", problems)
    columns = ", ".join(f"'{name}': 'VARCHAR'" for name in ("line_no", *source.fields))
    con.execute(
        f"""CREATE TABLE raw_{source.name} AS
        SELECT line_no::BIGINT AS line_no, * EXCLUDE line_no FROM read_csv(?, delim='\t', quote='',
          escape='', header=false, auto_detect=false, columns={{{columns}}}, encoding='utf-8',
          max_line_size=8000000)""",
        [str(clean)],
    )
    clean.unlink()
    loaded = _count(con, f"raw_{source.name}")
    if loaded != report.good:
        raise RuntimeError(f"{source.name}: kept {report.good} lines but loaded {loaded}")
    return {**report.__dict__, "loaded": loaded}


def _merge_recalls(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("""CREATE TABLE raw_rcl AS
      SELECT 'rcl_pre_2010' AS source, * FROM raw_rcl_pre_2010
      UNION ALL SELECT 'rcl_post_2010', * FROM raw_rcl_post_2010""")
    con.execute("DROP TABLE raw_rcl_pre_2010; DROP TABLE raw_rcl_post_2010")


def _typed_dates(con: duckdb.DuckDBPyConnection, observed: date) -> None:
    """Parse dates. Anything invalid becomes null and leaves a data-quality record."""
    con.execute(
        "CREATE TABLE data_quality(record VARCHAR, field VARCHAR, raw_value VARCHAR, issue VARCHAR)"
    )
    con.execute(f"""CREATE MACRO as_date(raw) AS (
      CASE WHEN regexp_full_match(raw, '\\d{{8}}')
            AND try_strptime(raw, '%Y%m%d')::DATE BETWEEN {EARLIEST} AND DATE '{observed}'
           THEN try_strptime(raw, '%Y%m%d')::DATE END)""")
    plan = {
        "cmpl": ("odino", ("faildate", "datea", "ldate")),
        "inv": ("nhtsa_action_number", ("odate", "cdate")),
        "rcl": ("campno", ("odate", "rcdate", "datea")),
    }
    for name, (record, fields) in plan.items():
        for field in fields:
            con.execute(f"""INSERT INTO data_quality
              SELECT DISTINCT {record}, '{name}.{field}', {field},
                CASE WHEN try_strptime({field}, '%Y%m%d') IS NULL THEN 'INVALID_DATE'
                     ELSE 'OUT_OF_RANGE' END
              FROM raw_{name} WHERE {field} IS NOT NULL AND as_date({field}) IS NULL""")
        replaced = ", ".join(f"as_date({f}) AS {f}" for f in fields)
        con.execute(f"CREATE TABLE {name}_row AS SELECT * REPLACE ({replaced}) FROM raw_{name}")
        con.execute(f"DROP TABLE raw_{name}")


def _incidents(con: duckdb.DuckDBPyConnection) -> None:
    """One row per complaint and vehicle, however many component rows it has."""
    con.execute("ALTER TABLE cmpl_row ADD COLUMN incident_key VARCHAR")
    con.execute(f"""UPDATE cmpl_row SET incident_key =
      CASE WHEN ldate >= {IDENTITY_CHANGE} THEN odino
           ELSE concat_ws('|', odino, coalesce(maketxt, ''), coalesce(modeltxt, ''),
                          coalesce(yeartxt, '')) END""")
    channel = " ".join(
        f"WHEN cmpl_type IN ({', '.join(repr(c) for c in codes)}) THEN '{name}'"
        for name, codes in CHANNELS.items()
    )
    con.execute(f"""CREATE TABLE incident AS
      WITH ranked AS (
        SELECT *, row_number() OVER (PARTITION BY incident_key
          ORDER BY prod_type IS DISTINCT FROM 'V', line_no) AS rank FROM cmpl_row),
      grouped AS (
        SELECT incident_key, count(*) AS row_count, max(datea) AS datea, max(ldate) AS ldate,
          max(faildate) AS faildate, bool_or(crash = 'Y') AS crash, bool_or(fire = 'Y') AS fire,
          coalesce(max(try_cast(injured AS INTEGER)), 0) AS injured,
          coalesce(max(try_cast(deaths AS INTEGER)), 0) AS deaths,
          list_sort(list(DISTINCT compdesc) FILTER (compdesc IS NOT NULL)) AS components
        FROM cmpl_row GROUP BY incident_key)
      SELECT g.incident_key, r.odino, r.maketxt AS make_raw, r.modeltxt AS model_raw,
        CASE WHEN try_cast(r.yeartxt AS INTEGER) BETWEEN 1900 AND 2100
             THEN r.yeartxt::INTEGER END AS model_year,
        r.prod_type, r.cmpl_type, CASE {channel} ELSE 'UNKNOWN' END AS intake_channel,
        r.state, g.* EXCLUDE incident_key
      FROM grouped g JOIN ranked r ON r.incident_key = g.incident_key AND r.rank = 1
      ORDER BY g.incident_key""")


def _narratives(con: duckdb.DuckDBPyConnection, observed: date) -> None:
    """Keep every distinct narrative as its own version, and date each incident.

    An incident is public from the latest of: the date it was added to the file, the date it was
    received, and any "UPDATED <date>" marker in its text. The marker often follows the added
    words, so new words can't be told apart from old ones and the whole record waits for it.
    No added date, or a marker we can't date, means it stays out of every past view.
    """
    con.execute("""CREATE TABLE narrative AS
      SELECT incident_key,
        row_number() OVER (PARTITION BY incident_key ORDER BY min(line_no)) AS version_no,
        sha256(cdescr) AS text_sha256, cdescr AS text, list_sort(list(line_no)) AS line_nos
      FROM cmpl_row WHERE cdescr IS NOT NULL GROUP BY incident_key, cdescr
      ORDER BY incident_key, version_no""")
    con.execute("CREATE TEMP TABLE marker(incident_key VARCHAR, raw VARCHAR, day DATE)")
    candidates = con.execute(
        "SELECT incident_key, text FROM narrative WHERE text ILIKE '%update%'"
    ).fetchall()
    _bulk(con, "marker", [(k, raw, day) for k, t in candidates for raw, day in update_dates(t)])
    con.execute(f"""INSERT INTO data_quality SELECT incident_key, 'narrative.update_marker', raw,
        CASE WHEN day IS NULL THEN 'INVALID_DATE' ELSE 'OUT_OF_RANGE' END
      FROM marker WHERE day IS NULL OR day > DATE '{observed}'""")
    con.execute(f"""CREATE OR REPLACE TABLE incident AS
      WITH m AS (
        SELECT incident_key, max(day) AS last,
          bool_or(day IS NULL OR day > DATE '{observed}') AS undatable
        FROM marker GROUP BY incident_key),
      dated AS (
        SELECT i.*, m.undatable, greatest(i.datea, i.ldate, m.last) AS latest
        FROM incident i LEFT JOIN m USING (incident_key))
      SELECT * EXCLUDE (undatable, latest),
        CASE WHEN datea IS NOT NULL AND undatable IS NOT TRUE THEN latest END AS visible_from,
        CASE WHEN datea IS NULL THEN 'NO_ADDED_DATE'
             WHEN undatable THEN 'UNDATABLE_UPDATE'
             WHEN datea = latest THEN 'ADDED'
             WHEN ldate = latest THEN 'RECEIVED'
             ELSE 'UPDATE_MARKER' END AS visibility_basis
      FROM dated ORDER BY incident_key""")


def _bulk(con: duckdb.DuckDBPyConnection, table: str, rows: list[tuple[Any, ...]]) -> None:
    if rows:
        columns = list(zip(*rows, strict=True))
        unnest = ", ".join("unnest(?)" for _ in columns)
        con.execute(f"INSERT INTO {table} SELECT {unnest}", [list(c) for c in columns])


def _families(con: duckdb.DuckDBPyConnection) -> None:
    table = load_aliases()
    counts = con.execute(
        "SELECT make_raw, model_raw, count(*) FROM incident GROUP BY ALL ORDER BY ALL"
    ).fetchall()
    named = []
    popularity: dict[tuple[str, str], dict[str, int]] = {}
    for make, model, n in counts:
        clean_make = " ".join((make or "").upper().split())
        family, method = model_family(table, clean_make, model or "")
        named.append((make, model, clean_make, family, method))
        if family:
            spellings = popularity.setdefault((clean_make, squash(family)), {})
            spellings[family] = spellings.get(family, 0) + n
    chosen = {k: min(v, key=lambda s, v=v: (-v[s], s)) for k, v in popularity.items()}  # type: ignore[misc]
    rows = []
    for make, model, clean_make, family, method in named:
        if family:
            common = chosen[(clean_make, squash(family))]
            method = "SPELLING" if common != family and method == "EXACT" else method
            family = common
        rows.append((make, model, clean_make, family, method))
    con.execute(
        "CREATE TABLE vehicle_name(make_raw VARCHAR, model_raw VARCHAR, make VARCHAR,"
        " family VARCHAR, method VARCHAR)"
    )
    _bulk(con, "vehicle_name", rows)
    con.execute("""CREATE OR REPLACE TABLE incident AS
      SELECT i.*, v.make, v.family, v.method AS family_method FROM incident i
      LEFT JOIN vehicle_name v ON v.make_raw IS NOT DISTINCT FROM i.make_raw
        AND v.model_raw IS NOT DISTINCT FROM i.model_raw ORDER BY incident_key""")


def _events(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("""CREATE TABLE investigation AS
      SELECT nhtsa_action_number AS action_number, make, model,
        CASE WHEN try_cast(year AS INTEGER) BETWEEN 1900 AND 2100 THEN year::INTEGER END
          AS model_year,
        list_sort(list(DISTINCT compname)) AS components, any_value(mfr_name) AS manufacturer,
        min(odate) AS opened, max(cdate) AS closed, list_sort(list(DISTINCT campno)
          FILTER (campno IS NOT NULL)) AS campaigns,
        min(subject) AS subject, min(summary) AS summary
      FROM inv_row GROUP BY ALL ORDER BY ALL""")
    con.execute("""CREATE TABLE recall AS
      SELECT campno AS campaign, maketxt AS make, modeltxt AS model,
        CASE WHEN try_cast(yeartxt AS INTEGER) BETWEEN 1900 AND 2100 THEN yeartxt::INTEGER END
          AS model_year,
        list_sort(list(DISTINCT compname)) AS components, min(mfgname) AS manufacturer,
        max(try_cast(potaff AS BIGINT)) AS potentially_affected,
        min(influenced_by) AS influenced_by,
        min(rcdate) AS received, CASE WHEN count(datea) > 0
          THEN greatest(max(datea), max(rcdate)) END AS visible_from,
        min(desc_defect) AS defect, min(conequence_defect) AS consequence,
        min(corrective_action) AS remedy
      FROM rcl_row GROUP BY ALL ORDER BY ALL""")
