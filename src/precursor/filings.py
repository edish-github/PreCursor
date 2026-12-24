"""Official documents outside the flat files: fetched once, pinned by hash, quoted by page."""

from __future__ import annotations

import io
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

import httpx
import yaml
from pydantic import BaseModel, ConfigDict
from pypdf import PdfReader

from precursor.config import ROOT, Config
from precursor.store import ObjectStore


class Listed(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    title: str
    recall: str
    written: date
    url: str
    file_sha256: str
    text_sha256: str
    visible_from: date | None
    note: str


@dataclass(frozen=True)
class Filing:
    id: str
    listed: Listed
    pages: tuple[str, ...]

    def find(self, quote: str) -> tuple[int, int, int]:
        """(page, start, end) of a quote. It must appear exactly once in the document."""
        hits = [
            (number, match.start(), match.end())
            for number, page in enumerate(self.pages, 1)
            for match in re.finditer(re.escape(quote), page)
        ]
        if len(hits) != 1:
            raise ValueError(f"the quote appears {len(hits)} times in {self.id}, not once")
        return hits[0]


def listed_filings() -> dict[str, Listed]:
    entries = yaml.safe_load((ROOT / "refs" / "filings.yaml").read_text())["filings"]
    return {name: Listed.model_validate(entry) for name, entry in entries.items()}


def extract_pages(pdf: bytes) -> bytes:
    """The text of each page as a JSON list. Line breaks become spaces, nothing else changes."""
    pages = [" ".join(p.extract_text().split()) for p in PdfReader(io.BytesIO(pdf)).pages]
    return json.dumps(pages, ensure_ascii=False).encode()


def fetch_filing(config: Config, name: str, listed: Listed) -> None:
    store = ObjectStore(config.data / "objects")
    if not store.path(listed.file_sha256).exists():
        response = httpx.get(
            listed.url, timeout=config.sources.timeout_seconds, follow_redirects=True
        )
        _put(store, [response.raise_for_status().content], listed.file_sha256, name)
    text = extract_pages(store.path(listed.file_sha256).read_bytes())
    _put(store, [text], listed.text_sha256, name)


def _put(store: ObjectStore, chunks: Iterable[bytes], expected: str, name: str) -> None:
    digest, _ = store.put(chunks)
    if digest != expected:
        raise ValueError(f"{name} does not match its pinned hash: found {digest}")


def load_filing(config: Config, name: str) -> Filing:
    listed = listed_filings()[name]
    path = ObjectStore(config.data / "objects").path(listed.text_sha256)
    if not path.exists():
        raise LookupError(f"{name} has not been downloaded; run `precursor ingest`")
    return Filing(name, listed, tuple(json.loads(path.read_bytes())))
