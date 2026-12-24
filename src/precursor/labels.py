"""Complaints labelled without seeing the readers' answers, and every method scored against them.

Three groups are drawn, because a plain random sample would hold almost no true reports. Each
complaint is weighted by how many it stands for, so the estimates describe all candidates.
"""

from __future__ import annotations

import csv
import json
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from precursor.config import Config
from precursor.corpus import connect, default_masker, mask
from precursor.reader.run import Stage, candidates, load_decisions, load_readings
from precursor.signatures import Mechanism
from precursor.stats.run import keyword_matches

SIZES = {"LIKELY": 60, "NEAR_MISS": 45, "RANDOM": 45}
ANSWERS = {"yes": True, "no": False}
RESAMPLES = 2000


@dataclass(frozen=True)
class Drawn:
    number: int
    key: str
    group: str
    weight: float


def folder(config: Config, mechanism: Mechanism) -> Path:
    return config.data / "labels" / mechanism.id


def write_sheet(config: Config, mechanism: Mechanism) -> Path:
    """The sheet to fill in, and a separate file saying which group each row came from."""
    first = load_readings(config, mechanism, Stage.SCREEN)
    with connect(config) as con:
        words = keyword_matches(con, mechanism)
    groups: dict[str, list[str]] = {name: [] for name in SIZES}
    for key, reading in sorted(first.items()):
        if reading.raw_verdict != "no":
            groups["LIKELY"].append(key)
        elif reading.incident_key in words:
            groups["NEAR_MISS"].append(key)
        else:
            groups["RANDOM"].append(key)
    rng = random.Random(config.seed)  # noqa: S311
    picks = []
    for name, keys in groups.items():
        chosen = rng.sample(keys, min(SIZES[name], len(keys)))
        picks += [(key, name, len(keys) / len(chosen)) for key in chosen]
    rng.shuffle(picks)
    drawn = [Drawn(n, *pick) for n, pick in enumerate(picks, 1)]

    texts = {f"{c.incident_key}|{c.text_sha256}": c for c in candidates(config, mechanism)}
    masker = default_masker()
    target = folder(config, mechanism)
    target.mkdir(parents=True, exist_ok=True)
    sheet = target / "sheet.csv"
    with sheet.open("w", newline="", encoding="utf-8-sig") as f:
        out = csv.writer(f)
        out.writerow(["number", "answer (yes, no or unsure)", "complaint"])
        for d in drawn:
            out.writerow([d.number, "", _safe(mask(masker, texts[d.key]).text)])
    (target / "drawn.json").write_text(json.dumps([d.__dict__ for d in drawn], indent=1))
    return sheet


def _safe(text: str) -> str:
    """Spreadsheets run cells that start with these characters as formulas."""
    return "'" + text if text.startswith(("=", "+", "-", "@")) else text


def read_answers(path: Path) -> dict[int, bool | None]:
    """Row number to yes, no, or None for unsure. Empty answers are left out."""
    found: dict[int, bool | None] = {}
    with path.open(newline="", encoding="utf-8-sig") as f:
        for number, answer, *_ in list(csv.reader(f))[1:]:
            word = answer.strip().lower()
            if word in ANSWERS:
                found[int(number)] = ANSWERS[word]
            elif word == "unsure":
                found[int(number)] = None
            elif word:
                raise ValueError(f"row {number} of {path.name} says {answer!r}")
    return found


def score(config: Config, mechanism: Mechanism, people: Sequence[Path] = ()) -> Any:
    """Each method against the settled answers, and agreement when two people labelled alone.

    None until somebody has labelled. Who did is stored beside the answers and always returned.
    """
    settled = folder(config, mechanism) / "answers.csv"
    if not settled.exists():
        return None
    who = json.loads(settled.with_suffix(".json").read_text())
    drawn = [Drawn(**d) for d in json.loads(
        (folder(config, mechanism) / "drawn.json").read_text())]  # fmt: skip
    truth = read_answers(settled)
    rows = [d for d in drawn if truth.get(d.number) is not None]
    first = load_readings(config, mechanism, Stage.SCREEN)
    second = load_readings(config, mechanism, Stage.SECOND)
    decisions = load_decisions(config, mechanism)
    with connect(config) as con:
        words = keyword_matches(con, mechanism)
    methods = {
        "keywords": {d.number: d.key.split("|")[0] in words for d in rows},
        "first reader alone": {d.number: first[d.key].verdict == "yes" for d in rows},
        "second reader alone": {
            d.number: d.key in second and second[d.key].verdict == "yes" for d in rows
        },
        "final decision": {d.number: decisions[d.key].outcome == "COUNTED" for d in rows},
    }
    return {
        "labelled_by": who["labelled_by"],
        "labelled": len(rows),
        "unsure": sum(v is None for v in truth.values()),
        "people": agreement(*(read_answers(p) for p in people)) if len(people) == 2 else None,
        "methods": {
            name: accuracy(rows, {n: bool(truth[n]) for n in said}, said, config.seed)
            for name, said in methods.items()
        },
    }


def agreement(a: Mapping[int, bool | None], b: Mapping[int, bool | None]) -> dict[str, float]:
    """Share of equal answers, and Cohen's kappa, which discounts agreement by chance."""
    both = sorted(a.keys() & b.keys())
    if not both:
        raise ValueError("the two sheets have no answered rows in common")
    same = sum(a[n] == b[n] for n in both) / len(both)
    chance = sum(
        (sum(a[n] is v for n in both) / len(both)) * (sum(b[n] is v for n in both) / len(both))
        for v in (True, False, None)
    )
    return {"rows": len(both), "same": same, "kappa": 1.0 if chance == 1 else
            (same - chance) / (1 - chance)}  # fmt: skip


def accuracy(
    rows: Sequence[Drawn], truth: Mapping[int, bool], said: Mapping[int, bool], seed: int
) -> dict[str, Any]:
    """Weighted precision and recall, with 95% intervals from resampling inside each group."""
    point = _rates(rows, truth, said)
    rng = random.Random(seed)  # noqa: S311
    groups = [[r for r in rows if r.group == g] for g in SIZES]
    samples = [
        _rates([rng.choice(g) for g in groups for _ in g], truth, said) for _ in range(RESAMPLES)
    ]
    result = {}
    for i, name in enumerate(("precision", "recall")):
        values = sorted(s[i] for s in samples if s[i] is not None)  # type: ignore[type-var]
        result[name] = {
            "value": point[i],
            "low": values[int(0.025 * len(values))] if values else None,
            "high": values[int(0.975 * len(values)) - 1] if values else None,
        }
    return result


def _rates(
    rows: Sequence[Drawn], truth: Mapping[int, bool], said: Mapping[int, bool]
) -> tuple[float | None, float | None]:
    right = sum(r.weight for r in rows if truth[r.number] and said[r.number])
    claimed = sum(r.weight for r in rows if said[r.number])
    real = sum(r.weight for r in rows if truth[r.number])
    return (right / claimed if claimed else None, right / real if real else None)
