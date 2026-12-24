"""Read-only access to the results file."""

from __future__ import annotations

import json
import lzma
import sqlite3
import tempfile
import threading
from pathlib import Path
from typing import Any

JSON_COLUMNS = {
    "includes", "excludes", "scope", "filter", "funnel", "calibration", "codes", "components",
    "known_when_flagged", "rejected", "complaint_keys", "document", "pages", "refs", "result",
}  # fmt: skip
FLAGS = {"crash", "fire", "redacted", "denied", "alone", "corrected", "matches"}


class Store:
    def __init__(self, path: Path) -> None:
        packed = path.with_name(path.name + ".xz")
        if not path.exists() and packed.exists():
            # The hosted copy travels compressed. Its own disk is read-only, so it opens elsewhere.
            path = Path(tempfile.mkdtemp()) / path.name
            path.write_bytes(lzma.decompress(packed.read_bytes()))
        self.uri = f"file:{path}?mode=ro&immutable=1"
        self.local = threading.local()

    def _connection(self) -> sqlite3.Connection:
        if not hasattr(self.local, "con"):
            self.local.con = sqlite3.connect(self.uri, uri=True)
            self.local.con.row_factory = sqlite3.Row
        con: sqlite3.Connection = self.local.con
        return con

    def rows(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        return [_decode(dict(r)) for r in self._connection().execute(sql, args)]

    def one(self, sql: str, *args: Any) -> dict[str, Any] | None:
        found = self.rows(sql, *args)
        return found[0] if found else None

    def count(self, sql: str, *args: Any) -> int:
        return int(self._connection().execute(sql, args).fetchone()["n"])

    def meta(self, key: str) -> Any:
        row = self.one("SELECT value FROM meta WHERE key = ?", key)
        if row is None:
            raise LookupError(f"the results file has no {key}")
        return json.loads(row["value"])


def _decode(row: dict[str, Any]) -> dict[str, Any]:
    for name, value in row.items():
        if name in JSON_COLUMNS and isinstance(value, str):
            row[name] = json.loads(value)
        elif name in FLAGS and value is not None:
            row[name] = bool(value)
    return row
