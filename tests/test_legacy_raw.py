"""The data side's raw records kept before 0.16.0, under `raw/`: moved once at
start into their kind's unit for the UTC day each was received, so the
windows take them as they take every other record, and still read by the
rows naming their old keys."""

from __future__ import annotations

import asyncio
import json
import shutil
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from meridian import edge

from tradier.__main__ import Custodian, Market, Process, Trading
from tradier.kinds import HISTORY, QUOTES, Store, tend, windows_from
from tradier.raw import RawStore

from conftest import at


class Moves:
    """The SDK's moves, a unit at a time, each removed once reported."""

    def __init__(self, base: Path) -> None:
        self.base = base
        self.moved: list[tuple[str, str, str]] = []
        self.stored: list[Any] = []

    async def archive_unit(self, kind: str, unit: str, **_: Any) -> None:
        self.moved.append(("archived", kind, unit))
        shutil.rmtree(self.base / unit)

    async def delete_unit(self, kind: str, unit: str, **_: Any) -> None:
        self.moved.append(("deleted", kind, unit))
        shutil.rmtree(self.base / unit)


def received(base: Path) -> list[int]:
    """When each record under `base` was received, a stream's lines each."""
    found: list[int] = []
    for path in sorted(base.rglob("*.json*")):
        text = path.read_text("utf-8")
        held = text.splitlines() if path.suffix == ".jsonl" else [text]
        found += [int(json.loads(record)["received_at_ns"]) for record in held]
    return found


def keep_legacy(base: Path, name: str, *records: dict[str, Any]) -> None:
    """A record as 0.15 kept it: under `raw/`, by its key, a stream's
    messages a line each."""
    path = base / "raw" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if name.endswith(".jsonl"):
        path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in records))
    else:
        path.write_text(json.dumps(records[0], indent=1, sort_keys=True))


def test_a_legacy_record_older_than_its_window_is_gone_after_one_tend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MERIDIAN_STORAGE_DIR", str(tmp_path))
    monkeypatch.setenv("MERIDIAN_PLUGIN_SHARDS", "2")
    monkeypatch.setattr(edge, "_serving", (0, 2))
    base = tmp_path / "shard-0"
    old, recent = at("2026-09-01", 10), at("2026-10-11", 10)
    keep_legacy(base, f"history/SPY/{old}-0.json", {"received_at_ns": old, "body": "old"})
    keep_legacy(base, f"history/SPY/{recent}-0.json", {"received_at_ns": recent, "body": "new"})

    process = Process()
    market = Market(process)
    process.state.lake = market
    process.roles = [market, Custodian(process), Trading(process)]
    process.open_storage()

    settings = {f"{HISTORY}_window_days": 7, f"{HISTORY}_past_window": "archived"}
    plugin = Moves(base)
    asyncio.run(tend(plugin, process.kinds, windows_from(settings), date(2026, 10, 12)))  # type: ignore[arg-type]

    assert ("archived", HISTORY, f"{HISTORY}/2026-09-01-legacy") in plugin.moved
    held = received(base / HISTORY)
    assert held == [recent], "the recent record is kept, the old one archived"
    assert not list((base / "raw").rglob("*.json*")), "nothing is left under raw/"


def test_a_row_naming_a_legacy_key_reads_its_record_before_the_move_and_after_it(
    tmp_path: Path,
) -> None:
    when = at("2026-09-30", 12)
    record = {"received_at_ns": when, "body": '{"quotes":{}}'}
    key = f"quotes/SPY/{when}-0"
    keep_legacy(tmp_path, f"{key}.json", record)
    store = RawStore(tmp_path, tmp_path / "raw")
    assert store.get(f"{key}#SPY/bid") == record, "read where it was kept"

    store.move_legacy()
    assert not (tmp_path / "raw" / f"{key}.json").exists()
    assert store.get(f"{key}#SPY/bid") == record, "read where it was moved"
    assert any(held.startswith(f"{QUOTES}/2026-09-30-legacy/") for held in store.records())

    store.move_legacy()
    again = RawStore(tmp_path, tmp_path / "raw")
    assert again.get(f"{key}#SPY/bid") == record, "after a restart, and a second move"


def test_a_streams_legacy_file_is_split_by_each_lines_day(tmp_path: Path) -> None:
    lines = [
        {"received_at_ns": at("2026-09-30", 19, 58), "message": {"n": 0}},
        {"received_at_ns": at("2026-09-30", 19, 59), "message": {"n": 1}},
        # 20:01 in New York is past midnight UTC: the next day's unit.
        {"received_at_ns": at("2026-09-30", 20, 1), "message": {"n": 2}},
    ]
    key = f"stream/2026-09-30/{at('2026-09-30', 9, 30)}"
    keep_legacy(tmp_path, f"{key}.jsonl", *lines)
    store = RawStore(tmp_path, tmp_path / "raw")
    store.move_legacy()

    assert not (tmp_path / "raw" / f"{key}.jsonl").exists()
    split = {
        path.relative_to(tmp_path).parts[1]: [
            json.loads(line)["message"]["n"] for line in path.read_text().splitlines()
        ]
        for path in tmp_path.glob(f"{QUOTES}/*/**/*.jsonl")
    }
    assert split == {"2026-09-30-legacy": [0, 1], "2026-10-01-legacy": [2]}
    for index, line in enumerate(lines):
        assert store.get(f"{key}#{index}") == line, f"message {index} read by its old key"


class Archive:
    """The SDK's archive as open-meridian 0.37.1 keeps it: an index of each
    unit archived, its files copied out, then removed from storage. A unit
    archived already is never archived again: where it is back in storage
    the SDK takes it for one archived before a restart removed it, and
    removes it with no move recorded; where it is not, it refuses."""

    def __init__(self, base: Path) -> None:
        self.base = base
        self.index: dict[str, list[int]] = {}
        self.removed_unrecorded: list[str] = []
        self.refused: list[str] = []
        self.stored: list[Any] = []

    async def archive_unit(self, kind: str, unit: str, **_: Any) -> None:
        source = self.base / unit
        if unit in self.index:
            if source.exists():
                self.removed_unrecorded.append(unit)
                shutil.rmtree(source)
                return
            self.refused.append(unit)
            raise ValueError(f"the unit {unit} is archived already")
        self.index[unit] = received(source)
        shutil.rmtree(source)


def test_a_legacy_record_on_a_day_whose_unit_was_archived_is_archived_by_the_next_tend(
    tmp_path: Path,
) -> None:
    """The upgrade day: 0.16.0 kept that day's later records in its unit,
    since archived; that day's earlier records, kept under `raw/`, are moved
    at a later start. They go in a unit of their own, never archived, which
    the next tend past its window archives: none of them removed unrecorded,
    no move refused."""
    store = RawStore(tmp_path, tmp_path / "raw")
    kinds = Store(tmp_path)
    archive = Archive(tmp_path)
    windows = windows_from({f"{QUOTES}_window_days": 7, f"{QUOTES}_past_window": "archived"})

    later = at("2026-10-12", 15)
    store.keep(f"quotes/SPY/{later}-0", {"received_at_ns": later, "body": "0.16.0's"})
    asyncio.run(tend(archive, kinds, windows, date(2026, 10, 20)))  # type: ignore[arg-type]
    assert list(archive.index) == [f"{QUOTES}/2026-10-12"]

    earlier = at("2026-10-12", 9)
    keep_legacy(
        tmp_path, f"quotes/SPY/{earlier}-0.json", {"received_at_ns": earlier, "body": "0.15's"}
    )
    store.move_legacy()
    moved = store.get(f"quotes/SPY/{earlier}-0")
    assert moved is not None and moved["body"] == "0.15's"

    asyncio.run(tend(archive, kinds, windows, date(2026, 10, 21)))  # type: ignore[arg-type]
    assert not archive.removed_unrecorded and not archive.refused
    assert sorted(t for times in archive.index.values() for t in times) == [earlier, later]
    assert not list(tmp_path.glob(f"{QUOTES}/**/*.json")), "nothing of the day is left in storage"
