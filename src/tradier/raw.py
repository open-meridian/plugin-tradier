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
continuing in the next day's file. A record kept before 0.16.0, under `raw/`
(`legacy`), is moved once at start into a unit of its kind's own for the UTC
day it was received (`<day>-legacy`), a stream's file split by each line's
day, so the windows take it too, even where that day's unit is archived
already; where each went is noted (`raw-legacy.json`), and a
row naming its old key reads it before the move and after it.

Where the records live: `meridian.edge.storage_dir()` when the deployment
grants the instance storage (`data` is an edge role), beside the account
side's kinds; a temporary directory in the tests; `recordings/`, git-ignored,
for `make live`, the account holder's live check (real recordings stay
theirs: the lake plan's Q11). No other plugin reads them.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .kinds import DATA_KINDS, LEGACY, QUOTES

log = logging.getLogger("tradier.raw")

_UNSAFE = re.compile(r"[^A-Za-z0-9._-]")
#: The kinds' own rule for a key's file (kinds.Store), so a key reads alike
#: through either.
_KIND_UNSAFE = re.compile(r"[^A-Za-z0-9._:-]")


#: Where each record kept before 0.16.0 went, by its path under `raw/`: a
#: record's new key, or a stream's runs of lines, each `[first line, new key,
#: its first line there, how many]`.
MOVED = "raw-legacy.json"


def _day(received_at_ns: int) -> str:
    return datetime.fromtimestamp(received_at_ns // 1_000_000_000, UTC).strftime("%Y-%m-%d")


def legacy_unit(received_at_ns: int) -> str:
    """The unit a record kept before 0.16.0 is moved into: one of its own
    for the UTC day it was received (`2026-10-12-legacy`), beside that day's
    unit. Never a unit 0.16.0 kept records in: on the day it was installed
    that unit may be archived already, and a unit is archived once."""
    return f"{_day(received_at_ns)}{LEGACY}"


def kept_as(key: str, received_at_ns: int) -> str:
    """The key a call's record is kept under: in its kind's unit for the day
    it was received (kinds.DATA_KINDS, `quotes` for a call not named)."""
    kind = DATA_KINDS.get(key.partition("/")[0], QUOTES)
    return f"{kind}/{_day(received_at_ns)}/{key}"


class RawStore:
    """Raw records as JSON files under one directory, by key."""

    def __init__(self, root: Path, legacy: Path | None = None) -> None:
        self.root = root
        #: Where a record kept before 0.16.0 was, moved from at start.
        self.legacy = legacy
        self._moves: tuple[Path, dict[str, Any]] | None = None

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
                return _line(stream, int(where))
        return self._moved_to(key, where)

    def _moved_to(self, key: str, where: str) -> dict[str, Any] | None:
        """A record kept before 0.16.0, where its move put it."""
        old = self._legacy_path(key)
        if old is None or self.legacy is None:
            return None
        rel = old.relative_to(self.legacy)
        moves = self._moved()
        went = moves.get(rel.as_posix())
        if isinstance(went, str) and self._path(went).exists():
            record: dict[str, Any] = json.loads(self._path(went).read_text(encoding="utf-8"))
            return record
        runs = moves.get(rel.with_suffix(".jsonl").as_posix())
        if isinstance(runs, list) and where.isdigit():
            index = int(where)
            for first, target, there, count in runs:
                if first <= index < first + count:
                    stream = self._path(target).with_suffix(".jsonl")
                    return _line(stream, there + index - first) if stream.exists() else None
        return None

    def _moved(self) -> dict[str, Any]:
        """The note of where each record kept before 0.16.0 went."""
        path = self.root / MOVED
        if self._moves is None or self._moves[0] != path:
            try:
                held = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
            except (OSError, ValueError):
                held = {}
            self._moves = (path, held if isinstance(held, dict) else {})
        return self._moves[1]

    def move_legacy(self) -> int:
        """Once at start: each record kept before 0.16.0 under `legacy` moved
        into a unit of its own for the UTC day it was received
        (`<kind>/<day>-legacy/<its old key>`), a stream's file split into one
        file a day by each line's, so the windows take them. Where each went
        is noted first (`raw-legacy.json`), then each file is renamed, or its
        days written whole, before the old one is removed: a move cut short is
        made again at the next start, and a row naming an old key reads it
        throughout. Says how many files moved."""
        if self.legacy is None or not self.legacy.is_dir():
            return 0
        found = sorted(
            p for p in self.legacy.rglob("*") if p.is_file() and p.suffix in (".json", ".jsonl")
        )
        if not found:
            return 0
        moves = dict(self._moved())
        plans: list[tuple[Path, dict[str, list[str]]]] = []
        for path in found:
            rel = path.relative_to(self.legacy).as_posix()
            kind = DATA_KINDS.get(rel.partition("/")[0], QUOTES)
            stem = rel[: -len(path.suffix)]
            text = path.read_text(encoding="utf-8")
            if path.suffix == ".json":
                moves[rel] = f"{kind}/{legacy_unit(_received(text, path))}/{stem}"
                plans.append((path, {}))
                continue
            runs: list[list[Any]] = []
            parts: dict[str, list[str]] = {}
            for index, line in enumerate(text.splitlines()):
                target = f"{kind}/{legacy_unit(_received(line, path))}/{stem}"
                lines = parts.setdefault(target, [])
                if runs and runs[-1][1] == target and runs[-1][0] + runs[-1][3] == index:
                    runs[-1][3] += 1
                else:
                    runs.append([index, target, len(lines), 1])
                lines.append(line)
            moves[rel] = runs
            plans.append((path, parts))
        note = self.root / MOVED
        _write(note, json.dumps(moves, indent=1, sort_keys=True))
        self._moves = (note, moves)
        for path, parts in plans:
            try:
                if path.suffix == ".json":
                    dest = self._path(moves[path.relative_to(self.legacy).as_posix()])
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(path, dest)
                    continue
                for target_key, lines in parts.items():
                    dest = self._path(target_key).with_suffix(".jsonl")
                    _write(dest, "".join(line + "\n" for line in lines))
                path.unlink()
            except FileNotFoundError:
                # Another process of the instance moved it first.
                continue
        for directory in sorted(
            (d for d in self.legacy.rglob("*") if d.is_dir()), key=lambda d: -len(d.parts)
        ):
            _remove_if_empty(directory)
        _remove_if_empty(self.legacy)
        log.info("moved %d raw record files kept before 0.16.0 into their kinds", len(plans))
        return len(plans)

    def records(self) -> Iterator[str]:
        """The key of each record of the data side's kinds in storage."""
        for kind in sorted(set(DATA_KINDS.values())):
            for path in sorted((self.root / kind).rglob("*.json*")):
                yield str(path.relative_to(self.root).with_suffix(""))


def _line(stream: Path, index: int) -> dict[str, Any] | None:
    """One message of a stream's file, by its index."""
    lines = stream.read_text(encoding="utf-8").splitlines()
    if index >= len(lines):
        return None
    message: dict[str, Any] = json.loads(lines[index])
    return message


def _received(text: str, path: Path) -> int:
    """When a record, or a stream's line, was received: as it says, or where it
    does not read, when its file was last written."""
    try:
        return int(json.loads(text)["received_at_ns"])
    except (ValueError, KeyError, TypeError):
        return path.stat().st_mtime_ns


def _write(path: Path, text: str) -> None:
    """A file written whole, or not at all: beside it, then renamed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f".{path.name}.{os.getpid()}.partial")
    partial.write_text(text, encoding="utf-8")
    os.replace(partial, path)


def _remove_if_empty(directory: Path) -> None:
    with contextlib.suppress(OSError):
        directory.rmdir()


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
