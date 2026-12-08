"""A record naming its listing by `ticker` alone, under a venue, and no
`symbol`: placed and priced by that ticker where the venue is one this plugin
lists (`ticker_venues`), on the connectivity `Trading` and the data role's
`Lake` alike; a share class placed as Tradier spells it. SIMULATED ONLY: the
simulated brokerage and the synthetic exchange, nothing reaching Tradier."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from meridian.plugin.v1 import operations_pb2 as ops
from meridian.roles.connectivity import Trader
from meridian.suites import Recorder

from tradier.__main__ import Trading
from trading_cases import INSTRUMENT, Rig, clock, placement

from conftest import Clock, synthetic_lake

#: The platform venue master's US composite, the venue a platform-minted US
#: equity's ticker is held under until its primary listing's MIC is stated.
US_COMPOSITE = "VEN-01M5XZVVMW5WSASNRRYCFJG0JN"
#: Nasdaq's venue master ID, as the venue master answers its MIC here.
NASDAQ = "VEN-01M5XZVVMW5WSASNRRYCFJ0NAS"
#: A venue this plugin does not list.
ELSEWHERE = "VEN-01M5XZVVMW5WSASNRRYCFJ0LSE"
#: Why a record holding a ticker under no venue listed is not placed.
NO_TICKER = (
    "the instrument's record holds no symbol, and no ticker under a venue this connection routes to"
)
#: Each MIC's venue master ID, as ResolveVenue answers it here.
VENUES = {"XNAS": NASDAQ, "XLON": ELSEWHERE}


def ticker_only(ticker: str, venue: str) -> ops.InstrumentRecord:
    """A record the platform minted: its listing by `ticker` under `venue`."""
    return ops.InstrumentRecord(
        instrument_id=INSTRUMENT,
        currency="USD",
        identifiers=[ops.Identifier(scheme="ticker", value=ticker, source=venue)],
    )


def by_mic(params: Any) -> ops.ResolveVenueResult:
    (named,) = params.identifiers
    known = VENUES.get(named.value, "")
    return ops.ResolveVenueResult(found=bool(known), venue=ops.VenueRecord(venue_id=known))


class Placing(Trader):
    """The SDK's Trader as this plugin's `Trading` lists its venues and
    spells a ticker."""

    ticker_venues = Trading.ticker_venues
    symbol_of_ticker = Trading.symbol_of_ticker


class Routed(Rig):
    """The plugin's rig, its Trader listing the venues `Trading` lists."""

    def make(self) -> Trader:
        trader = Placing(
            lambda: self.venue,
            now=clock,
            sent=self.sent,
            enabled=self.enabled,
            scope=lambda: self.scope,
            watched=self.watched,
            market_zone=self.market_zone,
            latency=self.latency,
        )
        self.recorder.bind(trader)
        trader.started.set()
        return trader


def placed_for(record: ops.InstrumentRecord) -> tuple[Recorder, Routed]:
    recorder = Recorder("tradier")
    recorder.answer("ResolveVenue", by_mic)
    rig = Routed(recorder)
    recorder.answer(
        "ResolveInstrument", lambda _: ops.ResolveInstrumentResult(found=True, instrument=record)
    )
    held = placement()
    rig.holds(held)
    asyncio.run(rig.hear(held))
    return recorder, rig


def sent_symbols(rig: Routed) -> list[str]:
    return [o["symbol"] for o in rig.brokerage.held["orders"] if o.get("tag")]


def test_a_ticker_under_the_us_composite_is_placed_by_it() -> None:
    recorder, rig = placed_for(ticker_only("AAPL", US_COMPOSITE))
    assert sent_symbols(rig) == ["AAPL"]
    (sent,) = recorder.on("ReportPlacement")
    assert sent.event == ops.PLACEMENT_EVENT_ACKNOWLEDGED


def test_a_ticker_under_nasdaqs_mic_is_placed_by_it() -> None:
    recorder, rig = placed_for(ticker_only("AAPL", "XNAS"))
    assert sent_symbols(rig) == ["AAPL"]
    (sent,) = recorder.on("ReportPlacement")
    assert sent.event == ops.PLACEMENT_EVENT_ACKNOWLEDGED


def test_a_share_class_ticker_is_placed_as_tradier_spells_it() -> None:
    recorder, rig = placed_for(ticker_only("BRK.B", US_COMPOSITE))
    assert sent_symbols(rig) == ["BRK/B"]
    (sent,) = recorder.on("ReportPlacement")
    assert sent.event == ops.PLACEMENT_EVENT_ACKNOWLEDGED


def test_a_ticker_under_a_venue_not_listed_is_rejected_with_nothing_sent() -> None:
    for venue in (ELSEWHERE, "XLON"):
        recorder, rig = placed_for(ticker_only("AAPL", venue))
        assert sent_symbols(rig) == []
        (rejected,) = recorder.on("ReportPlacement")
        assert rejected.event == ops.PLACEMENT_EVENT_REJECTED
        assert rejected.rejection_reason == ops.REJECTION_REASON_UNSUPPORTED
        kept = rig.store.get(rejected.raw_record.key)
        assert kept is not None and kept["stated"]["why"] == NO_TICKER, "the venues were read"


def lake_for(tmp_path: Path, record: ops.InstrumentRecord) -> tuple[Recorder, Any]:
    recorder = Recorder("tradier")
    recorder.answer("ResolveVenue", by_mic)
    lake = synthetic_lake(recorder, Clock(0), tmp_path)
    recorder.answer(
        "ResolveInstrument", lambda _: ops.ResolveInstrumentResult(found=True, instrument=record)
    )
    return recorder, lake


async def test_the_lake_names_a_ticker_under_the_us_composite(tmp_path: Path) -> None:
    _, lake = lake_for(tmp_path, ticker_only("AAPL", US_COMPOSITE))
    assert await lake.symbol_of(INSTRUMENT) == "AAPL"


async def test_the_lake_names_a_ticker_under_nasdaqs_mic(tmp_path: Path) -> None:
    _, lake = lake_for(tmp_path, ticker_only("AAPL", "XNAS"))
    assert await lake.symbol_of(INSTRUMENT) == "AAPL"


async def test_the_lake_names_no_ticker_under_a_venue_not_listed(tmp_path: Path) -> None:
    for venue in (ELSEWHERE, "XLON"):
        recorder, lake = lake_for(tmp_path / venue, ticker_only("AAPL", venue))
        assert await lake.symbol_of(INSTRUMENT) is None
        assert recorder.on("ResolveVenue"), "the venues it lists were read"
