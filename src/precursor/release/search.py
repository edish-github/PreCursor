"""Pack every complaint in a window so the site can test any words on it, without a model.

Each window has a compressed word index that holds no text, the counts the statistical test
needs, and, where there is room, the complaints themselves in compressed blocks. One more file
lists official recalls and investigations for the same vehicles.
"""

from __future__ import annotations

import json
import lzma
import sqlite3
import zlib
from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from contextlib import closing
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import yaml
from pydantic import BaseModel, ConfigDict

from precursor.config import ROOT, Config
from precursor.corpus import STUDY, connect
from precursor.masking import redact
from precursor.reader.watched import pack_opinions
from precursor.release.bulletins import pack_bulletins
from precursor.release.watchlist import build_watchlist, load_watchlist

BLOCK = 4096  # complaints per compressed block


class Window(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    title: str
    note: str
    visible_from: date
    visible_to: date
    model_years: tuple[int, int]
    texts: bool


def windows() -> dict[str, Window]:
    listed = yaml.safe_load((ROOT / "config" / "search_windows.yaml").read_text())["windows"]
    return {name: Window.model_validate(entry) for name, entry in listed.items()}


class WordGroup(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    words: list[str]
    typed: list[str]


def _word_groups() -> dict[str, Any]:
    listed = yaml.safe_load((ROOT / "config" / "word_groups.yaml").read_text())
    groups = [WordGroup.model_validate(g).model_dump() for g in listed["groups"]]
    distinctive = (ROOT / "refs" / "distinctive_models.txt").read_text().splitlines()
    return {
        "groups": groups,
        "ignored": listed["ignored"].split(),
        "joined": listed["joined"],
        "makes": listed["makes"],
        "models": distinctive,
    }


def search_folder(config: Config) -> Path:
    return config.data / "release" / "search"


def build_search(config: Config) -> dict[str, Any]:
    folder = search_folder(config)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "word_groups.json").write_text(json.dumps(_word_groups()))
    pack_opinions(config, folder)
    chosen = windows()
    with ProcessPoolExecutor(len(chosen) + 2) as pool:
        jobs = {n: pool.submit(_pack, config, folder, n, w) for n, w in chosen.items()}
        jobs["official"] = pool.submit(_official, config, folder)
        jobs["bulletins"] = pool.submit(pack_bulletins, config, folder, chosen["now"].model_years)
        sizes = {name: job.result() for name, job in jobs.items()}
    return sizes | {"watchlist": build_watchlist(config, folder, load_watchlist())}


def _pack(config: Config, folder: Path, name: str, window: Window) -> dict[str, Any]:
    with connect(config) as con:
        rows = _complaints(con, window)
    families = sorted({(r[1], r[2]) for r in rows})
    family = {f: i for i, f in enumerate(families)}
    labels = [sorted({_top(c) for c in r[5] or []}) for r in rows]
    names = sorted({x for found in labels for x in found})
    label = {x: i for i, x in enumerate(names)}
    first_month = window.visible_from.year * 12 + window.visible_from.month - 1
    texts = [redact(r[6]) for r in rows]

    arrays: dict[str, Any] = {
        "odino": np.array([int(r[0]) for r in rows], dtype=np.int32),
        "family": np.array([family[(r[1], r[2])] for r in rows], dtype=np.int16),
        "year": np.array([r[3] - window.model_years[0] for r in rows], dtype=np.int8),
        "month": np.array([_month(r[4]) - first_month for r in rows], dtype=np.int16),
        "label": np.array([label[x] for found in labels for x in found], dtype=np.int16),
        "label_end": np.cumsum([len(found) for found in labels], dtype=np.int32),
    }
    np.savez_compressed(folder / f"{name}.npz", allow_pickle=False, **arrays)
    about = {
        "title": window.title,
        "note": window.note,
        "visible_from": window.visible_from.isoformat(),
        "visible_to": window.visible_to.isoformat(),
        "model_years": window.model_years,
        "first_month": first_month,
        "months": _month(window.visible_to) - first_month + 1,
        "complaints": len(rows),
        "families": families,
        "labels": names,
        "texts": window.texts,
        "block": BLOCK,
    }
    _index(folder / f"{name}.index.xz", texts)
    _texts(folder / f"{name}.sqlite", texts if window.texts else [], about)
    size = sum(f.stat().st_size for f in folder.glob(f"{name}.*"))
    return {"complaints": len(rows), "models": len(families), "bytes": size}


def _complaints(con: duckdb.DuckDBPyConnection, window: Window) -> list[Any]:
    """Similar vehicles sit together, which compresses the text better."""
    return con.execute(
        f"""SELECT odino, make, family, model_year, visible_from, components,
          string_agg(text, chr(10) || chr(10) ORDER BY version_no)
        FROM incident JOIN narrative USING (incident_key) WHERE {STUDY}
        GROUP BY incident_key, odino, make, family, model_year, visible_from, components
        ORDER BY make, family, model_year, incident_key""",
        {
            "start": window.visible_from,
            "stop": window.visible_to,
            "first_year": window.model_years[0],
            "last_year": window.model_years[1],
        },
    ).fetchall()


def _index(path: Path, texts: list[str]) -> None:
    """Which complaints hold which words. Built in memory, stored compressed, loaded whole."""
    with closing(sqlite3.connect(":memory:")) as out:
        out.execute(
            "CREATE VIRTUAL TABLE word USING fts5("
            "text, content='', detail=none, columnsize=0, tokenize='porter unicode61')"
        )
        out.executemany("INSERT INTO word(rowid, text) VALUES (?, ?)", enumerate(texts))
        out.execute("INSERT INTO word(word) VALUES ('optimize')")
        out.commit()
        out.execute("VACUUM")
        path.write_bytes(lzma.compress(out.serialize()))


def _texts(path: Path, texts: list[str], about: dict[str, Any]) -> None:
    path.unlink(missing_ok=True)
    with closing(sqlite3.connect(path)) as out:
        out.execute("CREATE TABLE about(value TEXT)")
        out.execute("INSERT INTO about VALUES (?)", [json.dumps(about)])
        out.execute("CREATE TABLE block(number INTEGER PRIMARY KEY, body BLOB)")
        out.executemany("INSERT INTO block VALUES (?, ?)", _blocks(texts))
        out.commit()


def _official(config: Config, folder: Path) -> dict[str, Any]:
    """Every recall and investigation for the vehicles that can be searched."""
    chosen = windows().values()
    first = min(w.model_years[0] for w in chosen)
    last = max(w.model_years[1] for w in chosen)
    vehicles = """(SELECT DISTINCT make_raw, model_raw, make, family FROM incident
      WHERE prod_type = 'V' AND family IS NOT NULL) v"""
    with connect(config) as con:
        recalls = con.execute(
            f"""SELECT v.make, v.family, campaign, list_sort(list(DISTINCT model_year)),
              min(visible_from), max(potentially_affected),
              min(components[1]), min(defect), min(consequence)
            FROM recall r JOIN {vehicles} ON r.make = v.make_raw AND r.model = v.model_raw
            WHERE model_year BETWEEN ? AND ? AND visible_from IS NOT NULL
            GROUP BY ALL ORDER BY campaign, v.make, v.family""",
            [first, last],
        ).fetchall()
        cases = con.execute(
            f"""SELECT v.make, v.family, action_number, list_sort(list(DISTINCT model_year)),
              min(opened), min(subject), min(summary), list_distinct(flatten(list(campaigns)))
            FROM investigation i JOIN {vehicles} ON i.make = v.make_raw AND i.model = v.model_raw
            WHERE model_year BETWEEN ? AND ? AND opened IS NOT NULL
            GROUP BY ALL ORDER BY action_number, v.make, v.family""",
            [first, last],
        ).fetchall()
    actions: dict[str, tuple[Any, ...]] = {}
    covers = []
    for make, family, number, years, day, affected, part, defect, risk in recalls:
        text = zlib.compress(redact(f"{defect or ''} {risk or ''}".strip()).encode(), 9)
        actions.setdefault(number, ("RECALL", day.isoformat(), affected, part, text, None))
        covers.append((make, family, number, json.dumps(years)))
    for make, family, number, years, day, subject, summary, campaigns in cases:
        text = zlib.compress(redact(summary or "").encode(), 9)
        led_to = json.dumps(sorted(campaigns or []))
        actions.setdefault(number, ("INVESTIGATION", day.isoformat(), None, subject, text, led_to))
        covers.append((make, family, number, json.dumps(years)))
    path = folder / "official.sqlite"
    path.unlink(missing_ok=True)
    with closing(sqlite3.connect(path)) as out:
        out.execute(
            "CREATE TABLE action(number TEXT PRIMARY KEY, type TEXT, day TEXT, affected INTEGER,"
            " title TEXT, text BLOB, led_to TEXT) WITHOUT ROWID"
        )
        out.execute(
            "CREATE TABLE covers(make TEXT, family TEXT, number TEXT, model_years TEXT,"
            " PRIMARY KEY(make, family, number)) WITHOUT ROWID"
        )
        rows = ((number, *found) for number, found in sorted(actions.items()))
        out.executemany("INSERT INTO action VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
        out.executemany("INSERT INTO covers VALUES (?, ?, ?, ?)", covers)
        out.commit()
        out.execute("VACUUM")
    return {"actions": len(actions), "bytes": path.stat().st_size}


def _blocks(texts: list[str]) -> Iterable[tuple[int, bytes]]:
    groups = [texts[i : i + BLOCK] for i in range(0, len(texts), BLOCK)]
    with ThreadPoolExecutor(4) as pool:
        return enumerate(list(pool.map(lambda g: lzma.compress(_as_json(g).encode()), groups)))


def _as_json(texts: list[str]) -> str:
    return json.dumps(texts, ensure_ascii=False)


def _top(label: str) -> str:
    """NHTSA's main component, without the finer levels."""
    return " ".join(label.split(":")[0].split())


def _month(day: date) -> int:
    return day.year * 12 + day.month - 1
