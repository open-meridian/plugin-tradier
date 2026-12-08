"""Tradier refusing to answer an account's orders (a 401, say: the token does
not reach the account it names): Connection's Trading says so after the
read, in `read_connection`'s `trading.error` and on the page, and the head's
status warns; the next read Tradier answers clears it. SIMULATED ONLY: the
simulated brokerage, a refusal answered in Tradier's shape, nothing reaching
Tradier."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from meridian.roles import connectivity
from meridian.roles.connectivity import Trader
from meridian.suites import Recorder
from meridian.testing import PageClient

from tradier.__main__ import Process, Trading
from tradier.page import CONNECTION, State, connection_read, current, pages, status, use
from tradier.settings import SANDBOX, Config, Credentials
from tradier.synthetic_broker import SyntheticBroker
from tradier.vendor import Response
from trading_cases import CODE, Rig, clock

#: Tradier's words for a token that does not reach the account.
UNAUTHORIZED = f"Unauthorized Account: {CODE}"
SAID = f"{CODE}: the orders were not read: 401 {UNAUTHORIZED}"
TAB = {"tab": "trading"}


class Refusing:
    """The simulated brokerage, but an account's orders refused 401 while
    `refusing`, as Tradier refuses a token not paired with the account."""

    def __init__(self) -> None:
        self.brokerage = SyntheticBroker(clock)
        self.refusing = True

    @property
    def held(self) -> dict[str, Any]:
        return self.brokerage.held

    def __call__(
        self, method: str, url: str, headers: Mapping[str, str], body: bytes | None
    ) -> Response:
        if self.refusing and method == "GET" and f"/accounts/{CODE}/orders" in url:
            return Response(401, {"content-type": "text/plain"}, UNAUTHORIZED.encode())
        return self.brokerage(method, url, headers, body)


class Polled(Rig):
    """The plugin's own `Trading`, over the plugin's adapter and the
    refusing brokerage."""

    def make(self) -> Trader:
        process = Process()
        process.account.venue = self.venue  # type: ignore[assignment]
        process.state.scope = self.scope
        trader = Trading(process)
        self.recorder.bind(trader)
        trader.started.set()
        return trader


def polled() -> tuple[Refusing, Polled, PageClient]:
    refusing = Refusing()
    rig = Polled(Recorder("tradier"), broker=refusing)
    asyncio.run(rig.poll())
    key = Credentials("refused-token-000000000000000000001")
    config = Config(credentials=key, token_set=True, environment=SANDBOX)
    use(State(config=config, trader=rig.trader, store=rig.store, scope=rig.scope, venue=rig.venue))
    client = PageClient(pages, Recorder("tradier"), roles=("data", "connectivity"))
    return refusing, rig, client


def test_a_refused_read_of_the_orders_is_said_on_connection() -> None:
    _, rig, client = polled()
    assert rig.trader.shown.last_poll is not None, "the orders' read was made"
    read = client.call_tool("read_connection").data
    assert read["trading"]["error"] == SAID
    page = client.get(CONNECTION, "admin", **TAB).text
    assert "Last error" in page and UNAUTHORIZED in page


def as_drawn() -> Any:
    """Connection's record as the page draws it, market data answering:
    the data role's, with connectivity's Trading beside it."""
    state = current()
    trading = connectivity.trading_read(state.trader, [], "Paper")
    return replace(connection_read(state), entitled_at_vendor="Market data", trading=trading)


def test_a_refused_read_warns_on_the_head() -> None:
    """Market data answering, the orders refused: the head warns, and the
    connection's figure says why; answered, both are well."""
    refusing, rig, _ = polled()
    assert status(as_drawn()) == {"state": "warn", "label": "Answering"}
    answering = replace(connection_read(current()), entitled_at_vendor="Market data")
    assert status(answering, refused=SAID)["state"] == "warn", "as the figures ask it"
    refusing.refusing = False
    asyncio.run(rig.poll())
    assert status(as_drawn()) == {"state": "ok", "label": "Answering"}


def test_the_next_read_answered_clears_it() -> None:
    refusing, rig, client = polled()
    refusing.refusing = False
    asyncio.run(rig.poll())
    assert client.call_tool("read_connection").data["trading"]["error"] == ""
