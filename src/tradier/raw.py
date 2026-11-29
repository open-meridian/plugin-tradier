"""Tradier's raw responses, kept as the plugin's raw records (decisions/028).

Every response Tradier sends -- a refusal and a rate limit as much as a bar
-- is kept before anything is converted from it, exactly as
its bytes arrived, with the request that asked for it (its URL, and its
headers less Tradier's authentication header, which is never kept) and
the moment it was received. A row converted from it carries a
`RawRecordRef` whose key is the record's key, then `#` and where in the
record the row came from (`#0`, a history's first day; `#SPY/bid`, a
quote's side), so a person auditing a row follows it here and finds exactly
what Tradier said.

From 0.16.0 each record is kept in a unit a UTC day of its kind (kinds.py):
`chains`, `history` or `quotes`, by the call that asked for it, the key
`<kind>/<day>/<the call's key>`, so the account side's windows hold them too:
past its kind's `<kind>_window_days` a day's unit is archived, kept or
deleted as its `<kind>_past_window` says (kinds.tend). A stream's message
goes in the unit of the day it arrived, a session spanning midnight
continuing in the next day's file. A record kept before 0.16.0 stays where it
was (`legacy`), read by the rows naming it, and is never moved.

Where the records live: `meridian.edge.storage_dir()` when the deployment
grants the instance storage (`data` is an edge role), beside the account
side's kinds; a temporary directory in the tests; `recordings/`, git-ignored,
for `make live`, the account holder's live check (real recordings stay
theirs: the lake plan's Q11). No other plugin reads them.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .kinds import DATA_KINDS, QUOTES

_UNSAFE = re.compile(r"[^A-Za-z0-9._-]")
#: The kinds' own rule for a key's file (kinds.Store), so a key reads alike
#: through either.
_KIND_UNSAFE = re.compile(r"[^A-Za-z0-9._:-]")


def _day(received_at_ns: int) -> str:
    return datetime.fromtimestamp(received_at_ns // 1_000_000_000, UTC).strftime("%Y-%m-%d")


def kept_as(key: str, received_at_ns: int) -> str:
    """The key a call's record is kept under: in its kind's unit for the day
    it was received (kinds.DATA_KINDS, `quotes` for a call not named)."""
    kind = DATA_KINDS.get(key.partition("/")[0], QUOTES)
    return f"{kind}/{_day(received_at_ns)}/{key}"


class RawStore:
    """Raw records as JSON files under one directory, by key."""

    def __init__(self, root: Path, legacy: Path | None = None) -> None:
        self.root = root
        #: Where a record kept before 0.16.0 is, read and never moved.
        self.legacy = legacy

    def _path(self, key: str) -> Path:
        parts = [_KIND_UNSAFE.sub("_", part) or "_" for part in key.split("/")]
        return self.root.joinpath(*parts[:-1], parts[-1] + ".json")

    def _legacy_path(self, key: str) -> Path | None:
        if self.legacy is None:
            return None
        parts = [_UNSAFE.sub("_", part) or "_" for part in key.split("/")]
        return self.legacy.joinpath(*parts).with_suffix(".json")

    def keep(self, key: str, record: dict[str, Any]) -> str:
        """Keep one record of the call `key` names, in its kind's unit for the
        day it was received, and say the key it was kept under: a key already
        kept is never overwritten."""
        key = kept_as(key, int(record["received_at_ns"]))
        taken, n = key, 0
        while True:
            path = self._path(taken)
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                with path.open("x", encoding="utf-8") as out:
                    json.dump(record, out, indent=1, sort_keys=True)
                return taken
            except FileExistsError:
                # Another process kept one under the same moment: never
                # overwritten, the next free key instead.
                n += 1
                taken = f"{key}.{n}"

    def has(self, key: str) -> bool:
        """Whether the record `key` names (a whole answer) is in storage."""
        return self._path(key).is_file()

    def _stream_path(self, key: str) -> Path:
        return self._path(key).with_suffix(".jsonl")

    def get(self, ref_key: str) -> dict[str, Any] | None:
        """The record a row's reference names, and where in it: for a stream,
        the one message; else the whole record. None once it is gone. A key
        kept before 0.16.0 is read where it was kept."""
        key, _, where = ref_key.partition("#")
        paths = [self._path(key), self._legacy_path(key)]
        for path in (p for p in paths if p is not None):
            if path.exists():
                record: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
                return record
            stream = path.with_suffix(".jsonl")
            if stream.exists() and where.isdigit():
                lines = stream.read_text(encoding="utf-8").splitlines()
                if int(where) < len(lines):
                    message: dict[str, Any] = json.loads(lines[int(where)])
                    return message
        return None

    def records(self) -> Iterator[str]:
        """The key of each record of the data side's kinds in storage."""
        for kind in sorted(set(DATA_KINDS.values())):
            for path in sorted((self.root / kind).rglob("*.json*")):
                yield str(path.relative_to(self.root).with_suffix(""))


class StreamLog:
    """One stream session's messages, kept as a raw record a line each as they
    arrive (the record `RawStore.get` reads by `#index`), in the `quotes`
    unit of the day each arrived: a session spanning midnight UTC goes on in
    the next day's file. A day's file is opened once and its lines counted
    once, so keeping a message costs one write. A message saying no time it
    was received is kept as received now."""

    def __init__(self, store: RawStore, key: str) -> None:
        self.store = store
        self.key = key
        self.day = ""
        self.kept = ""
        self.count = 0
        self._out: Any = None

    def _open(self, day: str) -> None:
        if self._out is not None:
            self._out.close()
        self.day = day
        self.kept = f"{QUOTES}/{day}/{self.key}"
        path = self.store._stream_path(self.kept)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.count = sum(1 for _ in path.open(encoding="utf-8")) if path.exists() else 0
        self._out = path.open("a", encoding="utf-8")

    def keep(self, line: dict[str, Any]) -> str:
        """Keep one message; the key a row converted from it names."""
        if "received_at_ns" not in line:
            line = {"received_at_ns": time.time_ns(), **line}
        day = _day(int(line["received_at_ns"]))
        if day != self.day:
            self._open(day)
        self._out.write(json.dumps(line, sort_keys=True) + "\n")
        self._out.flush()
        index = self.count
        self.count += 1
        return f"{self.kept}#{index}"

    def close(self) -> None:
        if self._out is not None:
            self._out.close()
            self._out = None
