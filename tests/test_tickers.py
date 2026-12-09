"""A record naming its listing by `ticker` alone, under a venue, and no
`symbol` under this plugin's source: an equity or a fund (an ETF) placed and
priced by that ticker where the venue is one this plugin lists
(`ticker_venues`), on the connectivity `Trading` and the data role's `Lake`
alike. `Trading` sends only the symbol the record holds under `tradier`:
where it holds none, the ticker is looked up in Tradier's own symbol lookup
(`listed_symbols`), the one row equal to it on the record's listing venue is
resolved onto the record, and the record's symbol is sent. A share class
Tradier lists in another spelling is refused until a person records
Tradier's symbol. SIMULATED ONLY: the simulated brokerage and the synthetic
exchange, nothing reaching Tradier."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from meridian.plugin.v1 import operations_pb2 as ops
from meridian.roles.connectivity import ListedSymbol, Trader
from meridian.suites import Recorder

from tradier.__main__ import Process, Trading
from tradier.broker import Answer
from tradier.convert import US_COMPOSITE
from tradier.lake import Lake
from tradier.venue import EXCHANGES, TradierVenue
from trading_cases import INSTRUMENT, Rig, placement

from conftest import Clock, synthetic_lake

#: Exchanges' venue master IDs, as the venue master answers their MICs here.
NASDAQ = "VEN-01M5XZVVMW5WSASNRRYCFJ0NAS"
NYSE = "VEN-01M5XZVVMW5WSASNRRYCFJ0NYS"
ARCA = "VEN-01M5XZVVMW5WSASNRRYCFJ0ARC"
#: A venue this plugin does not list.
ELSEWHERE = "VEN-01M5XZVVMW5WSASNRRYCFJ0LSE"
#: Each MIC's venue master ID, as ResolveVenue answers it here.
VENUES = {"XNAS": NASDAQ, "XNYS": NYSE, "ARCX": ARCA, "XLON": ELSEWHERE}
HELD = "the instrument's record holds no symbol under tradier"
#: Why a record holding a ticker under no venue listed is not placed.
NO_TICKER = f"{HELD}, and no ticker under a venue this connection routes to"


def none_equal(ticker: str) -> str:
    return f"{HELD}, and tradier lists no symbol equal to its ticker {ticker}"


def ticker_only(
    ticker: str, venue: str, asset_class: int = ops.ASSET_CLASS_EQUITY
) -> ops.InstrumentRecord:
    """A record the platform minted: its listing by `ticker` under `venue`."""
    return ops.InstrumentRecord(
        instrument_id=INSTRUMENT,
        currency="USD",
        asset_class=asset_class,  # type: ignore[arg-type]
        identifiers=[ops.Identifier(scheme="ticker", value=ticker, source=venue)],
    )


def venue_of(params: Any) -> ops.ResolveVenueResult:
    (named,) = params.identifiers
    known = VENUES.get(named.value, "") if named.scheme == "iso10383" else ""
    return ops.ResolveVenueResult(found=bool(known), venue=ops.VenueRecord(venue_id=known))


class Book:
    """The deployment's record, as ResolveInstrument reads it; a resolve
    meeting it by its ticker joins its other identifiers, as core's does for
    an instance whose roles may record them."""

    def __init__(self, record: ops.InstrumentRecord) -> None:
        self.record = record

    def read(self, _: Any) -> ops.ResolveInstrumentResult:
        return ops.ResolveInstrumentResult(found=True, instrument=self.record)

    def resolve(self, params: Any) -> ops.ResolveIdentifierResult:
        held = {(i.scheme, i.value, i.source) for i in self.record.identifiers}
        if not any((i.scheme, i.value, i.source) in held for i in params.identifiers):
            return ops.ResolveIdentifierResult(found=False)
        for each in params.identifiers:
            if (each.scheme, each.value, each.source) not in held:
                self.record.identifiers.append(each)
        return ops.ResolveIdentifierResult(found=True, instrument_id=INSTRUMENT)


class Routed(Rig):
    """The plugin's own `Trading`, over the plugin's adapter and the
    simulated brokerage."""

    def make(self) -> Trader:
        process = Process()
        process.account.venue = self.venue  # type: ignore[assignment]
        process.state.scope = self.scope
        trader = Trading(process)
        trader.enabled = self.enabled
        self.recorder.bind(trader)
        trader.started.set()
        return trader


def placed_for(record: ops.InstrumentRecord) -> tuple[Recorder, Routed, Book]:
    recorder = Recorder("tradier")
    recorder.answer("ResolveVenue", venue_of)
    rig = Routed(recorder)
    book = Book(record)
    recorder.answer("ResolveInstrument", book.read)
    recorder.answer("ResolveIdentifier", book.resolve)
    held = placement()
    rig.holds(held)
    asyncio.run(rig.hear(held))
    return recorder, rig, book


def sent_symbols(rig: Routed) -> list[str]:
    return [o["symbol"] for o in rig.brokerage.held["orders"] if o.get("tag")]


def looked_up(rig: Routed) -> list[tuple[str, str]]:
    return [asked for asked in rig.brokerage.asked if asked[1] == "/markets/lookup"]


def symbols_held(book: Book) -> list[tuple[str, str]]:
    return [(i.value, i.source) for i in book.record.identifiers if i.scheme == "symbol"]


def rejected_why(recorder: Recorder, rig: Routed) -> str:
    (rejected,) = recorder.on("ReportPlacement")
    assert rejected.event == ops.PLACEMENT_EVENT_REJECTED
    assert rejected.rejection_reason == ops.REJECTION_REASON_UNSUPPORTED
    kept = rig.store.get(rejected.raw_record.key)
    assert kept is not None
    return str(kept["stated"]["why"])


def test_trading_and_the_lake_read_tickers_for_equities_and_funds() -> None:
    both = {ops.ASSET_CLASS_EQUITY, ops.ASSET_CLASS_FUND}
    assert set(Trading.ticker_asset_classes) == both
    assert set(Lake.ticker_asset_classes) == both
    assert Trading.ticker_venues == Lake.ticker_venues
    assert Trading.symbol_of_ticker is None, "no spelling of the plugin's own"


def test_an_etf_named_by_ticker_is_placed_under_the_symbol_tradier_lists() -> None:
    recorder, rig, book = placed_for(ticker_only("SPY", "ARCX", ops.ASSET_CLASS_FUND))
    assert looked_up(rig) == [("GET", "/markets/lookup")]
    (resolved,) = recorder.on("ResolveIdentifier")
    assert [(i.scheme, i.value, i.source) for i in resolved.identifiers] == [
        ("ticker", "SPY", "ARCX"),
        ("symbol", "SPY", "tradier"),
    ]
    assert symbols_held(book) == [("SPY", "tradier")]
    assert sent_symbols(rig) == ["SPY"]
    (sent,) = recorder.on("ReportPlacement")
    assert sent.event == ops.PLACEMENT_EVENT_ACKNOWLEDGED


def test_an_equity_named_by_ticker_under_nasdaqs_mic_is_sent_with_the_resolved_symbol() -> None:
    recorder, rig, book = placed_for(ticker_only("AAPL", "XNAS"))
    (resolved,) = recorder.on("ResolveIdentifier")
    assert [(i.value, i.source) for i in resolved.identifiers] == [
        ("AAPL", "XNAS"),
        ("AAPL", "tradier"),
    ]
    assert symbols_held(book) == [("AAPL", "tradier")]
    assert sent_symbols(rig) == ["AAPL"]


def test_a_share_class_tradier_lists_in_another_spelling_is_refused_with_nothing_sent() -> None:
    # Tradier lists Berkshire's B shares as BRK/B: no row equals BRK.B, so
    # nothing is recorded or sent until a person records Tradier's symbol.
    recorder, rig, book = placed_for(ticker_only("BRK.B", "XNYS"))
    assert looked_up(rig), "Tradier's lookup was asked"
    assert sent_symbols(rig) == []
    assert not recorder.on("ResolveIdentifier")
    assert symbols_held(book) == []
    assert rejected_why(recorder, rig) == none_equal("BRK.B")


def test_a_share_class_whose_tradier_symbol_a_person_recorded_is_sent_under_it() -> None:
    record = ticker_only("BRK.B", "XNYS")
    record.identifiers.append(ops.Identifier(scheme="symbol", value="BRK/B", source="tradier"))
    recorder, rig, _ = placed_for(record)
    assert not looked_up(rig) and not recorder.on("ResolveIdentifier")
    assert sent_symbols(rig) == ["BRK/B"]


def test_a_ticker_under_the_us_composite_is_sent_as_the_symbol_resolved() -> None:
    # Tradier names a listing's exchange, never the composite: the plugin
    # answers each row on its exchange's MIC and on the US composite too.
    recorder, rig, book = placed_for(ticker_only("AAPL", US_COMPOSITE))
    (resolved,) = recorder.on("ResolveIdentifier")
    assert [(i.value, i.source) for i in resolved.identifiers] == [
        ("AAPL", US_COMPOSITE),
        ("AAPL", "tradier"),
    ]
    assert symbols_held(book) == [("AAPL", "tradier")]
    assert sent_symbols(rig) == ["AAPL"]


def test_no_venue_is_asked_by_tradiers_exchange_code() -> None:
    recorder, rig, _ = placed_for(ticker_only("AAPL", "XNAS"))
    assert sent_symbols(rig) == ["AAPL"]
    asked = [(i.scheme, i.source) for p in recorder.on("ResolveVenue") for i in p.identifiers]
    assert ("symbol", "tradier") not in asked


def test_a_row_on_an_exchange_outside_the_table_is_left_out() -> None:
    # SYNOTC is listed on "V", Tradier's "OTC other".
    recorder, rig, _ = placed_for(ticker_only("SYNOTC", "XNAS"))
    assert sent_symbols(rig) == []
    assert rejected_why(recorder, rig) == none_equal("SYNOTC")


def test_tradiers_exchange_codes_are_mapped_to_five_mics() -> None:
    assert EXCHANGES == {"A": "XASE", "N": "XNYS", "P": "ARCX", "Q": "XNAS", "Z": "BATS"}


class Looked:
    """A brokerage whose symbol lookup answers `value`."""

    synthetic = True

    def __init__(self, value: Any) -> None:
        self.value = value

    def lookup(self, ticker: str) -> Answer:
        return Answer(self.value, "raw", datetime.now(UTC))


def row(symbol: str, code: str) -> dict[str, str]:
    return {"symbol": symbol, "exchange": code, "type": "stock", "description": symbol}


@pytest.mark.parametrize(
    ("said", "rows"),
    [
        (
            {"securities": {"security": [row("AAPL", "Q"), row("AAPLX", "V")]}},
            [ListedSymbol("AAPL", "XNAS"), ListedSymbol("AAPL", US_COMPOSITE)],
        ),
        (
            {"securities": {"security": row("SPY", "P")}},
            [ListedSymbol("SPY", "ARCX"), ListedSymbol("SPY", US_COMPOSITE)],
        ),
        ({"securities": None}, []),
        ({"securities": "null"}, []),
    ],
    ids=["several", "one", "none", "none-as-text"],
)
def test_each_shape_of_the_lookup_is_answered_by_the_table(
    said: Any, rows: list[ListedSymbol]
) -> None:
    venue = TradierVenue(Looked(said))  # type: ignore[arg-type]
    assert venue.listed("AAPL") == rows


def test_a_ticker_under_a_venue_not_listed_is_rejected_with_nothing_sent() -> None:
    for venue in (ELSEWHERE, "XLON"):
        recorder, rig, _ = placed_for(ticker_only("AAPL", venue))
        assert sent_symbols(rig) == [] and not looked_up(rig)
        assert rejected_why(recorder, rig) == NO_TICKER, "the venues were read"


def lake_for(tmp_path: Path, record: ops.InstrumentRecord) -> tuple[Recorder, Any]:
    recorder = Recorder("tradier")
    recorder.answer("ResolveVenue", venue_of)
    lake = synthetic_lake(recorder, Clock(0), tmp_path)
    recorder.answer(
        "ResolveInstrument", lambda _: ops.ResolveInstrumentResult(found=True, instrument=record)
    )
    return recorder, lake


async def test_the_lake_names_an_etf_by_its_ticker(tmp_path: Path) -> None:
    _, lake = lake_for(tmp_path, ticker_only("SPY", "ARCX", ops.ASSET_CLASS_FUND))
    assert await lake.symbol_of(INSTRUMENT) == "SPY"


async def test_the_lake_names_an_equity_by_its_ticker_under_nasdaqs_mic(tmp_path: Path) -> None:
    _, lake = lake_for(tmp_path, ticker_only("AAPL", "XNAS"))
    assert await lake.symbol_of(INSTRUMENT) == "AAPL"


async def test_the_lake_names_a_ticker_under_the_us_composite(tmp_path: Path) -> None:
    _, lake = lake_for(tmp_path, ticker_only("AAPL", US_COMPOSITE))
    assert await lake.symbol_of(INSTRUMENT) == "AAPL"


async def test_the_lake_names_no_ticker_under_a_venue_not_listed(tmp_path: Path) -> None:
    for venue in (ELSEWHERE, "XLON"):
        recorder, lake = lake_for(tmp_path / venue, ticker_only("AAPL", venue))
        assert await lake.symbol_of(INSTRUMENT) is None
        assert recorder.on("ResolveVenue"), "the venues it lists were read"
