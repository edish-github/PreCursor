"""Failure mechanisms and the taxonomy they are written in."""

from __future__ import annotations

import re
from datetime import date
from functools import cached_property
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from precursor.config import ROOT

LATEST_TAXONOMY = "1.1.0"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Node(Strict):
    definition: str
    includes: str | None = None
    excludes: str | None = None


class Axis(Strict):
    source: str
    nodes: dict[str, Node]


class Taxonomy(Strict):
    version: str
    fixed_on: date
    axes: dict[str, Axis]

    def ids(self, axis: str) -> list[str]:
        return list(self.axes[axis].nodes)


class CandidateFilter(Strict):
    """Chooses which narratives the AI reads. It only ever sees the narrative text."""

    any_word_starting_with: tuple[str, ...] = Field(min_length=1)

    @cached_property
    def pattern(self) -> str:
        words = "|".join(re.escape(w) for w in self.any_word_starting_with)
        return rf"(?i)\b(?:{words})"

    def matches(self, text: str) -> bool:
        return re.search(self.pattern, text) is not None


class Scope(Strict):
    visible_from: date
    visible_to: date
    model_years: tuple[int, int]


class Question(Strict):
    """What a model is asked about each complaint."""

    id: str = Field(pattern=r"^[a-z0-9-]+$")
    version: int
    taxonomy: str = "1.0.0"
    condition: str | None = None
    definition: str
    includes: tuple[str, ...] = Field(min_length=1)
    excludes: tuple[str, ...] = Field(min_length=1)


class Mechanism(Question):
    title: str
    fixed_on: date
    author: str
    origin: str
    function: str
    mode: str
    filter: CandidateFilter
    read_limit: int | None = None  # read a random sample when the filter selects more
    scope: Scope
    examples: tuple[str, ...]

    @property
    def is_benchmark(self) -> bool:
        return self.id.startswith("bench-")

    @model_validator(mode="after")
    def nodes_exist(self) -> Mechanism:
        taxonomy = load_taxonomy(self.taxonomy)
        for axis, node in (
            ("FUNCTION", self.function),
            ("MODE", self.mode),
            ("CONDITION", self.condition),
        ):
            if node is not None and node not in taxonomy.axes[axis].nodes:
                raise ValueError(f"{node} is not a {axis} in taxonomy {taxonomy.version}")
        return self


def load_taxonomy(version: str = "1.0.0") -> Taxonomy:
    path = ROOT / "config" / "taxonomy" / f"tax-{version}.yaml"
    return Taxonomy.model_validate(yaml.safe_load(path.read_text()))


def load_mechanism(path: Path) -> Mechanism:
    return Mechanism.model_validate(yaml.safe_load(path.read_text()))


def load_mechanisms() -> dict[str, Mechanism]:
    """The product's own mechanisms, plus the ones written for benchmark cases."""
    folders = (ROOT / "config" / "mechanisms", ROOT / "benchmark" / "cases")
    found = [load_mechanism(p) for folder in folders for p in sorted(folder.glob("*.yaml"))]
    return {m.id: m for m in found}
