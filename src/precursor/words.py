"""Test words on every packed complaint, with the same statistics as the AI results.

No model is involved. A match means the words appear, not that the failure was confirmed.
The hosted site imports this module, so it must not need the pipeline's libraries.
"""

from __future__ import annotations

import json
import lzma
import re
import sqlite3
import threading
from collections import Counter
from collections.abc import Iterable
from contextlib import closing
from functools import lru_cache
from itertools import combinations
from pathlib import Path
from typing import Any

import numpy as np

from precursor.api.store import Store
from precursor.stats.panel import Evidence, Floats, Ints, Panel, first_true

MAX_GROUPS = 4
# A fixed shuffle of the vehicles for the landscape, so each keeps its place in every search. This
# one was chosen because it keeps the vehicles in the worked example apart. It affects no result.
PLACES = 627
WORD = re.compile(r"\w{2,40}")
# Four-word runs shared by two texts. Runs found in many texts are stock phrases, and very short
# texts share wording by chance.
SAME_TEXT = 0.4
SHORTEST = 12
COMMON_RUN = 12


OPINIONS = "opinions.json.xz"  # an AI's reading of some reports, beside the packed windows


class Window:
    """One packed window, opened on first use."""

    def __init__(self, folder: Path, name: str) -> None:
        self.texts = Store(folder / f"{name}.sqlite")
        self.about = json.loads(self.texts.rows("SELECT value FROM about")[0]["value"])
        # The word index lives in memory. One connection is shared, one query at a time.
        self.lock = threading.Lock()
        self.index = sqlite3.connect(":memory:", check_same_thread=False)
        self.index.deserialize(lzma.decompress((folder / f"{name}.index.xz").read_bytes()))
        with np.load(folder / f"{name}.npz") as stored:
            self.cells = {k: stored[k].astype(np.int64) for k in stored.files}
        a = self.about
        self.families = [(make, family) for make, family in a["families"]]
        first, last = a["model_years"]
        shape = (len(self.families), last - first + 1, a["months"])
        self.panel = Panel(self.families, first, a["first_month"], self._count(shape, None), {})

        total = self.panel.counts.sum(axis=(1, 2))
        self.by_complaints = [self.families[i] for i in np.argsort(-total, kind="stable")]
        # Vehicle places in the landscape: families in display order, and each family's place.
        self.order = np.random.default_rng(PLACES).permutation(len(self.families))
        self.place = np.argsort(self.order)

    def _count(self, shape: tuple[int, int, int], rows: Ints | None) -> Ints:
        at = tuple(self.cells[k] if rows is None else self.cells[k][rows]
                   for k in ("family", "year", "month"))  # fmt: skip
        out = np.zeros(shape, dtype=np.int64)
        np.add.at(out, at, 1)
        return out

    def matches(self, query: str) -> Ints:
        with self.lock:
            found = self.index.execute(
                "SELECT rowid FROM word WHERE word MATCH ?", [query]
            ).fetchall()
        return np.array([r for (r,) in found], dtype=np.int64)

    def counts(self, rows: Ints) -> Ints:
        return self._count(self.panel.shape, rows)

    def rise(self, reports: Ints) -> list[tuple[int, int, int]]:
        """Matching complaints by landscape place and month."""
        monthly = reports.sum(axis=1)
        family, month = np.nonzero(monthly)
        return [(int(self.place[f]), int(m), int(monthly[f, m]))
                for f, m in zip(family, month, strict=True)]  # fmt: skip

    def until(self, month: int) -> Panel:
        """The complaints that were public by the end of a month, and nothing later."""
        p = self.panel
        return Panel(p.families, p.first_year, p.first_month, p.counts[:, :, : month + 1], {})

    def labels(self, row: int) -> list[str]:
        ends = self.cells["label_end"]
        start = int(ends[row - 1]) if row else 0
        return [self.about["labels"][i] for i in self.cells["label"][start : int(ends[row])]]

    @lru_cache(maxsize=8)  # noqa: B019 - windows live as long as the server
    def _block(self, number: int) -> list[str]:
        body = self.texts.rows("SELECT body FROM block WHERE number = ?", number)[0]["body"]
        found: list[str] = json.loads(lzma.decompress(body))
        return found

    def text(self, row: int) -> str | None:
        if not self.about["texts"]:
            return None
        number, place = divmod(row, self.about["block"])
        text: str = self._block(number)[place]
        return text


def as_query(groups: list[list[str]]) -> str:
    """Words only, each one quoted, so nothing typed can act as a query."""
    if not all(WORD.fullmatch(w) for g in groups for w in g):
        raise ValueError("only plain words can be searched")
    return " AND ".join("(" + " OR ".join(f'"{w}"' for w in g) + ")" for g in groups)


def named_vehicle(
    listed: dict[str, Any], families: list[tuple[str, str]], text: str
) -> tuple[str, dict[str, str | None] | None]:
    """The sentence without the vehicle it names or any year, and that vehicle.

    A name must never become a search word: owners name their own vehicle, so searching for "ford"
    makes every Ford stand out. A model without its make counts only if the name is distinctive,
    since "escape" and "focus" are ordinary words. `families` starts with the most complained about.
    """
    said = re.findall(r"[A-Z0-9]+(?:['\u2019]T\b)?", text.upper())
    said = [w for w in said if not re.fullmatch(r"(19|20)[0-9]{2}", w)]

    def plain(name: str) -> str:
        return re.sub(r"[^A-Z0-9]", "", name)

    def places(name: str) -> set[int]:
        """Where the name is said, spaced any way: CR-V, CR V or CRV."""
        spans = ((i, j) for i in range(len(said)) for j in range(i + 1, min(i + 7, len(said) + 1)))
        return {k for i, j in spans if "".join(said[i:j]) == plain(name) for k in range(i, j)}

    joined = {"".join(said[i:j]) for i in range(len(said)) for j in range(i + 1, i + 7)}

    def find(names: Iterable[str]) -> str | None:
        # The first of the longest, so the vehicle with more complaints wins a tie.
        return max(
            (n for n in names if plain(n) in joined), key=lambda n: len(plain(n)), default=None
        )

    models = {f: m for m, f in reversed(families)}
    said_as = {m: m for m, _ in families} | {k.upper(): v for k, v in listed["makes"].items()}
    makers = {name: make for name, make in said_as.items() if plain(name) in joined}
    # Small makes share names with better-known models: Escape, Renegade, Cruiser.
    first = {name: next(i for i, (m, _) in enumerate(families) if m == makers[name])
             for name in makers}  # fmt: skip
    shadowed = {name for name in makers
                if any(name in f.split() for _, f in families[: first[name]])}  # fmt: skip
    pairs = {
        f"{name} {family}": (name, family)
        for m, family in families if plain(family) in joined
        for name, make in makers.items() if make == m
    }  # fmt: skip
    both = max(pairs, key=lambda p: len(places(pairs[p][0]) | places(pairs[p][1])), default=None)
    maker, family = pairs[both] if both else (None, None)
    if not both:
        maker = find(n for n in makers if n not in shadowed)
        if maker is None:
            family = find(f for f in models if f in listed["models"])
    make = makers[maker] if maker else models[family] if family else None
    word = family
    if maker and family is None:
        # "Chevy Bolt" is sold as the Bolt EV and the Bolt EUV. The word still isn't the problem.
        mine = [f for m, f in families if m == make]
        word = find(f.split()[0] for f in mine)
        same = [f for f in mine if word and f.split()[0] == word]
        family = same[0] if len(same) == 1 else None
    named = {k for name in {maker, word, *(makers.keys() - shadowed)} if name for k in places(name)}
    rest = " ".join(w for k, w in enumerate(said) if k not in named)
    return rest, {"make": make, "family": family} if make else None


def suggest(listed: dict[str, Any], text: str) -> dict[str, list[Any]]:
    """Word groups for a typed sentence, and the words left out. The same stemming as the index."""
    ignored = set(listed["ignored"])
    # "won't" is one word to an owner. Its halves would each be searched for.
    whole = re.sub(r"\b\w+['\u2019]t\b", " ", text.lower())
    for pair in listed["joined"]:
        whole = re.sub(rf"\b{pair}\b", pair.replace(" ", ""), whole)
    typed = [w for w in re.findall(r"\w{2,40}", whole) if w not in ignored]
    chosen: list[list[str]] = []
    left_out: list[str] = []
    seen: set[int] = set()
    with closing(sqlite3.connect(":memory:")) as con:
        con.execute("CREATE VIRTUAL TABLE t USING fts5(text, tokenize='porter unicode61')")
        con.executemany(
            "INSERT INTO t(rowid, text) VALUES (?, ?)",
            enumerate(" ".join(g["words"] + g["typed"]) for g in listed["groups"]),
        )
        for word in dict.fromkeys(typed):
            known = {
                r for (r,) in con.execute("SELECT rowid FROM t WHERE t MATCH ?", [f'"{word}"'])
            }
            if known & seen:
                continue
            if len(chosen) == MAX_GROUPS:
                left_out.append(word)
                continue
            seen |= {min(known)} if known else set()
            chosen.append(listed["groups"][min(known)]["words"] if known else [word])
    return {"groups": chosen, "left_out": left_out}


def of_vehicle(w: Window, rows: Ints, family: int, first: int, last: int) -> Ints:
    year = w.cells["year"][rows] + w.panel.first_year
    kept = rows[(w.cells["family"][rows] == family) & (year >= first) & (year <= last)]
    ordered: Ints = kept[np.lexsort((w.cells["odino"][kept], w.cells["month"][kept]))]
    return ordered


def leads(evidence: Evidence, minimum: int) -> list[int]:
    """One cohort per model: flagged ones by date, then the strongest of the rest."""
    never = evidence.log10_e.shape[1]
    ranked = sorted(
        (
            (never if (m := first_true(evidence.corrected[i])) is None else m,
             -float(evidence.log10_e[i, -1]), c.last_year - c.first_year, i)
            for i, c in enumerate(evidence.cohorts)
            if evidence.reports[i, -1] >= minimum and evidence.registered[i, -1]
        ),
    )  # fmt: skip
    best: dict[tuple[str, str], int] = {}
    for *_, i in ranked:
        best.setdefault((evidence.cohorts[i].make, evidence.cohorts[i].family), i)
    return sorted(
        best.values(),
        key=lambda i: (not evidence.corrected[i].any(), -float(evidence.log10_e[i, -1]), i),
    )


def describe(
    w: Window,
    evidence: Evidence,
    i: int,
    rows: Ints,
    average: Floats,
) -> dict[str, Any]:
    cohort = evidence.cohorts[i]
    index = w.families.index((cohort.make, cohort.family))
    years = slice(cohort.first_year - w.panel.first_year, cohort.last_year - w.panel.first_year + 1)
    mine = of_vehicle(w, rows, index, cohort.first_year, cohort.last_year)
    spread = Counter(x for row in mine for x in w.labels(int(row)))
    corrected, alone = first_true(evidence.corrected[i]), first_true(evidence.alone[i])
    reports = evidence.reports[i]
    changed = np.nonzero(np.diff(reports, prepend=0))[0]
    return {
        "make": cohort.make,
        "family": cohort.family,
        "first_year": cohort.first_year,
        "last_year": cohort.last_year,
        "state": "FLAGGED" if corrected is not None else "WATCH" if alone is not None else "BELOW",
        "corrected_month": None if corrected is None else w.panel.month_label(corrected),
        "alone_month": None if alone is None else w.panel.month_label(alone),
        "reports": int(reports[-1]),
        "expected": round(float(average[index, years].sum()), 2),
        "complaints": int(evidence.complaints[i, -1]),
        "log10_e": float(evidence.log10_e[i, -1]),
        "components": [{"label": x, "complaints": n} for x, n in spread.most_common(8)],
        "timeline": [
            {
                "month": w.panel.month_label(int(m)),
                "reports": int(reports[m]),
                "log10_e": round(float(evidence.log10_e[i, m]), 3),
            }
            for m in changed
        ],
    }


def spans(
    w: Window, evidence: Evidence, make: str, family: str
) -> list[tuple[int, dict[str, int]]]:
    """Every group of model years that can be tested for a vehicle, with its place in the test."""
    return [
        (i, {
            "first_year": c.first_year, "last_year": c.last_year,
            "reports": int(evidence.reports[i, -1]), "complaints": int(evidence.complaints[i, -1]),
        })
        for i, c in enumerate(evidence.cohorts)
        if (c.make, c.family) == (make, family) and evidence.registered[i, -1]
    ]  # fmt: skip


def alike(texts: dict[int, str]) -> list[dict[str, Any]]:
    """Pairs that may be one event reported twice: shared wording, or one naming the other."""
    runs: dict[tuple[str, ...], list[int]] = {}
    sizes: dict[int, int] = {}
    pairs: dict[tuple[int, int], dict[str, Any]] = {}
    for number, text in texts.items():
        spoken = re.findall(r"\w+", text.lower())
        found = {tuple(spoken[i : i + 4]) for i in range(len(spoken) - 3)}
        sizes[number] = len(found)
        for run in found:
            runs.setdefault(run, []).append(number)
        for named in {int(n) for n in re.findall(r"\b\d{8}\b", text)} & texts.keys() - {number}:
            pairs[min(number, named), max(number, named)] = {"why": "NAMED", "shared": None}
    shared: Counter[tuple[int, int]] = Counter()
    for numbers in runs.values():
        if len(numbers) <= COMMON_RUN:
            shared.update(combinations(sorted(numbers), 2))
    for (a, b), n in shared.items():
        smaller = min(sizes[a], sizes[b])
        if smaller >= SHORTEST and n / smaller >= SAME_TEXT:
            pairs.setdefault((a, b), {"why": "SAME_WORDS", "shared": round(n / smaller, 2)})
    return [{"first": str(a), "second": str(b), **p} for (a, b), p in sorted(pairs.items())]
