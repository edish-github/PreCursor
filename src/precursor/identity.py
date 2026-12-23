"""Vehicle names: which model strings mean the same vehicle, and which we can't place."""

from __future__ import annotations

import re
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict

from precursor.config import ROOT


class AliasTable(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: int
    unresolved_models: tuple[str, ...]
    strip_suffixes: tuple[str, ...]
    aliases: dict[str, dict[str, str]]


def load_aliases(path: Path | None = None) -> AliasTable:
    raw = yaml.safe_load((path or ROOT / "refs" / "aliases.yaml").read_text())
    return AliasTable.model_validate(raw)


def squash(name: str) -> str:
    """Spelling-insensitive key: F-150, F150 and F 150 are the same."""
    return re.sub(r"[^A-Z0-9]", "", name.upper())


def model_family(table: AliasTable, make: str, model: str) -> tuple[str | None, str]:
    """(family, method). Family is None when the model can't be identified."""
    name = " ".join(model.upper().split())
    if name in table.unresolved_models:
        return None, "UNRESOLVED"
    method = "EXACT"
    words = name.split(" ")
    while len(words) > 1 and words[-1] in table.strip_suffixes:
        words.pop()
        method = "SUFFIX"
    name = " ".join(words)
    alias = table.aliases.get(" ".join(make.upper().split()), {}).get(name)
    return (alias, "ALIAS") if alias else (name, method)
