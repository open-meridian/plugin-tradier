"""The data side's raw records under the account side's windows (kinds.py):
each answer of the market data kept in a unit a UTC day of its kind --
`chains`, `history` or `quotes` -- and moved past the kind's window as its
`<kind>_past_window` setting says, so storage holds none older than the
window."""

from __future__ import annotations

import asyncio
import json
import shutil
from datetime import date
from pathlib import Path
from typing import Any

from tradier.kinds import CHAINS, HISTORY, KINDS, QUOTES, Store, tend, windows_from
from tradier.raw import RawStore, StreamLog
from tradier.synthetic import SyntheticTransport, exchange
from tradier.vendor import Tradier

from conftest import at, no_wait


class Moves:
    """The plugin's moves as the SDK makes them, a unit at a time: each
    removed from storage once reported, archived or deleted."""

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


def read_market(tradier: Tradier, store: RawStore, log: StreamLog, now: int) -> None:
    """One round of what the data side asks Tradier, and a stream message."""
    expiration = next(iter(exchange()["options"]["SPY"]["chains"]))
    tradier.history("SPY", "2026-09-01", "2026-09-30")
    tradier.calendar(2026, 10)
    tradier.quotes(["SPY"])
    tradier.expirations("SPY")
    tradier.chain("SPY", expiration)
    log.keep({"received_at_ns": now, "message": {"type": "quote", "symbol": "SPY", "n": now}})


def received(base: Path) -> list[int]:
    """When each record in storage was received, a stream's lines each."""
    found: list[int] = []
    for path in base.rglob("*.json*"):
        lines = path.read_text("utf-8").splitlines() if path.suffix == ".jsonl" else []
        for record in [json.loads(line) for line in lines] or [json.loads(path.read_text())]:
            found.append(int(record["received_at_ns"]))
    return found


def test_a_run_past_the_window_holds_no_raw_record_older_than_it(tmp_path: Path) -> None:
    clock = {"now": at("2026-10-01", 10)}
    store = RawStore(tmp_path)
    tradier = Tradier(
        store,
        None,
        transport=SyntheticTransport(),
        keyless=True,
        limiter=no_wait(),
        clock_ns=lambda: clock["now"],
        sleep=lambda _: None,
    )
    log = StreamLog(store, "stream/session")
    read_market(tradier, store, log, clock["now"])
    clock["now"] = at("2026-10-12", 10)
    read_market(tradier, store, log, clock["now"])
    log.close()

    settings: dict[str, object] = {}
    for kind, past in ((CHAINS, "deleted"), (HISTORY, "archived"), (QUOTES, "deleted")):
        settings[f"{kind}_window_days"] = 7
        settings[f"{kind}_past_window"] = past
    plugin = Moves(tmp_path)
    today = date(2026, 10, 12)
    asyncio.run(tend(plugin, Store(tmp_path), windows_from(settings), today))  # type: ignore[arg-type]

    cutoff = at("2026-10-05", 0)
    held = received(tmp_path)
    assert held, "the latest day's records are kept"
    assert all(when >= cutoff for when in held), "nothing older than the window is held"
    assert sorted(plugin.moved) == [
        ("archived", HISTORY, f"{HISTORY}/2026-10-01"),
        ("deleted", CHAINS, f"{CHAINS}/2026-10-01"),
        ("deleted", QUOTES, f"{QUOTES}/2026-10-01"),
    ]
    stored = {span.record_kind for span in plugin.stored}
    assert {CHAINS, HISTORY, QUOTES} <= stored
    assert {CHAINS, HISTORY, QUOTES} <= {kind.name for kind in KINDS}


def test_a_stream_message_is_kept_in_the_unit_of_the_day_it_arrived(tmp_path: Path) -> None:
    store = RawStore(tmp_path)
    log = StreamLog(store, "stream/session")
    first = log.keep({"received_at_ns": at("2026-10-01", 19, 59), "message": {"n": 1}})
    later = log.keep({"received_at_ns": at("2026-10-01", 20, 1), "message": {"n": 2}})
    log.close()
    assert first.startswith(f"{QUOTES}/2026-10-01/")
    assert later.startswith(f"{QUOTES}/2026-10-02/"), "after midnight UTC, the next day's unit"
    assert store.get(first) == {"received_at_ns": at("2026-10-01", 19, 59), "message": {"n": 1}}
    assert store.get(later) == {"received_at_ns": at("2026-10-01", 20, 1), "message": {"n": 2}}
