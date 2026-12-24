"""An AI's own reading of the reports behind watched problems.

It is an opinion to set beside a person's, and it never changes a count or a date: those treat
every vehicle alike, and only some vehicles are read here. The model gets the same masked text as
everywhere else, isn't told the vehicle, and its quotes are checked in code.
"""

from __future__ import annotations

import json
import lzma
from collections.abc import Callable
from pathlib import Path
from typing import Any

from precursor.config import Config
from precursor.corpus import by_key, connect
from precursor.masking import redact
from precursor.reader.client import ModelClient
from precursor.reader.run import load_readings, read
from precursor.release.watchlist import Pattern, load_watchlist
from precursor.signatures import Question
from precursor.words import OPINIONS, Window, as_query, of_vehicle

STAGE = "opinion"
CARS = 3  # for each problem, the ones that stand out most
MOST_REPORTS = 150


def question(pattern: Pattern) -> Question:
    return Question(
        id=f"watched-{pattern.id}",
        version=1,
        definition=f"{pattern.title}.",
        includes=("The owner reports it as something that happened to this vehicle.",),
        excludes=(
            "The same words used about a different part, problem or product.",
            "Only a recall notice, a wait for a repair, or a worry that it might happen.",
        ),
    )


def reports(folder: Path, pattern: Pattern) -> list[str]:
    """The complaints to read, from the vehicles that stand out most for this problem."""
    window = Window(folder, load_watchlist().window)
    listed = json.loads((folder / "watchlist.json").read_text())["items"]
    cars = [i for i in listed if i["pattern"] == pattern.id and i["reports"] <= MOST_REPORTS]
    cars.sort(key=lambda i: -i["log10_e"])
    rows = window.matches(as_query(pattern.groups))
    found: set[str] = set()
    for car in cars[:CARS]:
        family = window.families.index((car["make"], car["family"]))
        of_car = of_vehicle(window, rows, family, car["first_year"], car["last_year"])
        found |= {str(n) for n in window.cells["odino"][of_car]}
    return sorted(found)


def read_watched(
    config: Config, client: ModelClient, folder: Path, pattern: Pattern, log: Callable[[str], None]
) -> dict[str, Any]:
    with connect(config) as con:
        newest = {c.incident_key: c for c in by_key(con, reports(folder, pattern))}
    reader = config.reader.watched
    return read(config, client, reader, question(pattern), list(newest.values()), STAGE, log)


def pack_opinions(config: Config, folder: Path) -> int:
    """What the site shows: the verdict and the owner's words for each complaint read."""
    packed = {}
    for pattern in load_watchlist().patterns:
        found = load_readings(config, question(pattern), STAGE).values()
        packed[pattern.id] = {
            r.incident_key: [r.verdict, redact(r.failure.quote) if r.failure else ""] for r in found
        }
    about = {"model": config.reader.watched.model, "read": {k: v for k, v in packed.items() if v}}
    (folder / OPINIONS).write_bytes(lzma.compress(json.dumps(about, sort_keys=True).encode()))
    return sum(len(v) for v in packed.values())
