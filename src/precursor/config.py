"""Settings. One file, strictly validated, hashed into every run record."""

from __future__ import annotations

import hashlib
from collections.abc import Hashable
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

ROOT = Path(__file__).resolve().parents[2]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Sources(Strict):
    base_url: str
    timeout_seconds: float


class Statistics(Strict):
    alpha: float = Field(gt=0, lt=1)
    null_odds_ratio: float = Field(ge=1)
    alternatives: tuple[float, ...] = Field(min_length=1)
    fdr_q: float = Field(gt=0, lt=1)
    min_incidents: int = Field(ge=1)
    min_months: int = Field(ge=1)
    cohort_window_years: int = Field(ge=2)
    cohort_min_complaints: int = Field(ge=1)
    max_publicity_share: float = Field(gt=0, le=1)

    @model_validator(mode="after")
    def alternatives_exceed_null(self) -> Statistics:
        if min(self.alternatives) <= self.null_odds_ratio:
            raise ValueError("every alternative must be larger than null_odds_ratio")
        return self


class ReaderModel(Strict):
    model: str
    thinking: str | None
    batch_size: int = Field(ge=1, le=100)
    per_minute: float = Field(gt=0)


class Reader(Strict):
    screen: ReaderModel
    second: ReaderModel
    tie_breaker: ReaderModel
    detail: ReaderModel
    benchmark_screen: ReaderModel
    benchmark_second: ReaderModel
    benchmark_tie_breaker: ReaderModel
    benchmark_shared_tie_breaker: tuple[str, ...]
    watched: ReaderModel
    timeout_seconds: float
    reject_sample: int
    negative_audit: int


class Config(Strict):
    version: int
    data_dir: Path
    seed: int
    sources: Sources
    statistics: Statistics
    reader: Reader

    @property
    def data(self) -> Path:
        return self.data_dir if self.data_dir.is_absolute() else ROOT / self.data_dir

    @property
    def ledger_path(self) -> Path:
        return self.data / "work" / "ledger.duckdb"

    @property
    def digest(self) -> str:
        """Identifies the settings, except the data folder, which can't change a result."""
        return hashlib.sha256(self.model_dump_json(exclude={"data_dir"}).encode()).hexdigest()


class NoDuplicates(yaml.SafeLoader):
    """YAML silently keeps the last of two equal keys. Here that is an error."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Hashable, Any]:
        keys = [self.construct_object(k, deep=True) for k, _ in node.value]
        if repeated := {k for k in keys if keys.count(k) > 1}:
            raise ValueError(f"repeated settings: {sorted(repeated)}")
        return super().construct_mapping(node, deep)


def load_config(path: Path | None = None) -> Config:
    text = (path or ROOT / "config" / "precursor.yaml").read_text()
    raw = yaml.load(text, Loader=NoDuplicates)  # noqa: S506
    return Config.model_validate(raw)
