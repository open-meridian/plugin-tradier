# meridian-tradier

Tradier's US equity and ETF market data in an [Open Meridian](https://open-meridian.dev)
deployment, its accounts as Tradier states them, and the orders a desk
places at Tradier. Three roles:

- `data`: daily closes and bars, live prices and quotes, and its time and
  sales as trades, put into the deployment's lake for the plugins that
  value and show a book.
- `connectivity` (from 0.6.0, contract 22): the placements a desk's `ems`
  names this instance on, placed at Tradier, in its developer sandbox
  (paper trading) or live, and what Tradier did with them:
  acknowledgements, rejections, changes, cancels, and fills with their
  settlement dates; from 0.7.0 (contract 23) the fills of orders placed in
  Tradier's own web app too, reported on no placement for the desk to
  accept or answer DK.
- `custody` (from 0.7.0, contract 23): Tradier's view of each account the
  token reaches -- its positions and cash, settled and pending, and its
  history -- which the deployment's operations reconcile the book against.

It is the second half of the retail pair, beside
[meridian-alpaca](https://github.com/open-meridian/plugin-alpaca): both
pass the same suites of the SDK, unchanged.

**Status:** 0.16.1, on open-meridian 0.39.0, contract 31 (from contract 30, each dataset's
terms and pricing in words, and how a gap in it is recovered; a row key's
valid time fixed, below; an option chain's raw record kept only when the
chain changed): one class for
each role it holds -- the data role's `Market` (the SDK's listings feed
and its option chains), custody's `Custodian`, connectivity's `Trading`
(the SDK's `Trader`) -- registered with `meridian.run`, and its stream kept
open by the SDK's supervisor (`helpers.sessions`, ruling 1027). From
contract 28: option chains
in two datasets of their own, `options` and `options_delayed` (ruling 660),
an underlying's series, quotes, open interest and volume under its record,
keyed by OCC symbol and never minted; each live row's feed delay recorded
and its quality judged at the edge, the latency reported. From contract
27: one Connection for market data and orders, the SDK's
(`connection_pages`, ruling 457), and Raw records the SDK's, no page or
template copied between plugins (rulings 202 and 457); the placement types
it takes declared (DMA alone: Tradier takes no request for quote). Its
connectivity work is the SDK's (`meridian.roles.connectivity`), its
listings in the lake too (`meridian.roles.data.listings`), its chains on
the SDK's helpers (`meridian.helpers.chains`); the environment its session
reached on its venue catalogue, the agents' demo-only guard's second key;
its whole declaration, and its documentation in [docs/](docs/), which a
deployment shows on its Documentation tab; the daily dataset names the US
equity calendar (contract 24's `calendar_id`). Its pins are the released
SDK, CLI 0.1.65 and core v31 (31c7ce7), by tag and digest.

## What it serves

| Dataset | What | From | Arrives | A gap recovered by |
|---|---|---|---|---|
| `daily` | each listing's close and daily bar (open, high, low, close, volume) for a business date, New York's day ending at the 16:00 close | Tradier's daily history, consolidated across exchanges | pulled when a reader's read is wanted; pushed once a session's close is final, for the listings it has served | backfill |
| `live` | the last trade's price (`last`), the best bid and ask; the best bid and offer as a quote, with its sizes in shares | Tradier's quotes, consolidated from every exchange, real time for a Tradier Brokerage account holder | pulled for a read; while a standing want stands, prices kept current once a minute and quotes streamed, at most one a second per listing | the stream only |
| `live_delayed` | the same as `live` (ruling 551, one dataset per timeliness), declaring a 15-minute delay | Tradier's developer sandbox, delayed 15 minutes, recorded while Environment is Sandbox (`live` while it is Live) | pulled for a read; while a standing want stands, kept current once a minute; never streamed | none |
| `options` | an underlying's option chain: each series' terms (the platform's listed-option template), its best bid and offer with sizes in contracts, its open interest and volume, under the underlying and keyed by OCC symbol | Tradier's option expirations and chains, real time for a Tradier Brokerage account holder; recorded while Environment is Live | pulled for a want of an underlying's series, quotes or statistics, every expiration; while a standing want stands, each expiration kept current at most once a minute | none |
| `options_delayed` | the same as `options` (ruling 660, one dataset per timeliness), declaring a 15-minute delay | Tradier's developer sandbox, recorded while Environment is Sandbox | as `options` | none |
| `trades` | each time and sale with the platform's trade attributes and Tradier's sequence number | Tradier's stream | streamed for the listings under a standing want | the stream only |

- A daily price is keyed by a plain date, Tradier's own `date`. A day still
  forming is recorded and restated under the same row as it fills, until
  its close is final. Tradier states no VWAP or trade count for a day.
- A last price names the exchange its trade printed on, by Tradier's own
  code, resolved to the deployment's venue master; the best bid and ask are
  consolidated and name none. Tradier's codes are not yet in the venue
  master, so each is reported as a venue the deployment does not hold, kept
  as reported on the row, and named once curation adds it.
- One spelling of a share class: Tradier spells Berkshire's B shares
  `BRK/B`; the plugin names the listing `BRK.B`, as meridian-alpaca does,
  and asks Tradier in its own spelling.
- Tradier states quote sizes in hundreds of shares; a quote carries them
  converted to shares.
- Every number is exact, read from Tradier's own text and never through a
  float. A value that does not convert is counted on the Datasets page,
  never recorded.
- Every response, and every stream event, is kept first as a raw record in
  the storage the deployment grants the plugin, without the token or a
  session's ID; every row names the one it came from.
- An option chain's answer is kept only when it changed: a standing want
  reads each expiration as often as once a minute, day and night, and an
  answer whose body is the same as the last one kept for that underlying
  and expiration (compared by a SHA-256 digest of the URL and the body) is
  not kept again. Its rows name that last record, which holds exactly the
  values they were read from. Nothing in Tradier's chain is left out of the
  comparison: the body states no time of its asking (its times are each
  series' own, and a quote's time is read from them); when it was received
  and Tradier's rate-limit headers are kept beside the body, outside it. A
  refusal or a rate limit is kept every time; after a restart, or where the
  last record is no longer in storage, the next answer is kept. The rows
  the lake receives are unchanged.
- How long the market data's raw records are kept is the deployment
  admin's, as for the accounts' (from 0.16.0): each answer is kept under
  one of three kinds, `chains` (option chains and their expirations, 7 days
  by default), `history` (daily history and the market calendar, 30 days)
  and `quotes` (quotes, the stream's session and its messages, 7 days), in a
  unit a UTC day. Past its window a day's unit is archived, kept or
  deleted, as the kind's `<kind>_past_window` setting says, through the
  SDK, and the Summary says what each kind holds. Records kept before
  0.16.0, under `raw/`, are still read, and are not moved.
- What a day keeps at the defaults, from the synthetic recordings (a real
  account's answers are larger; the account holder's own recording sizes
  them): a quote answer is about 0.8 KB, read once a minute for each
  standing want of `live`, about 1.2 MB a day and 8 MB over its window; a
  chain about 1.5 to 3 KB an expiration (a real chain of a few hundred
  strikes is some hundred KB), read as often as once a minute and kept only
  when it changed, so at most about 4 MB a day an expiration, 30 MB over
  its window; a day's history about 0.5 KB a subject, and a month's
  calendar about 2 KB; a stream message about 0.1 KB.
- Keeping none is not offered yet: every row the lake receives from the
  SDK's listings feed must name the raw record it came from, so the
  shortest window, a day, is the least kept.
- Each row under its own record's key: where the deployment holds two
  records of one listing (one Tradier's, one a custodian's, not yet merged),
  each record's rows are its own, the key naming the record
  (`SPY:1d:2026-10-08@LCL-...`), never one recorded over the other. A day
  read again unchanged is kept unchanged. Rows recorded before 0.2.0 keep
  their keys and stand beside the new ones.
- A row key fixes its valid time (spec/the-lake rule 5; open-meridian
  0.36.3): an option series' open interest and volume are valid from the
  start of the market day they describe, in New York, never when they were
  read. A series' terms keep their key's first valid time and first
  underlying, held across restarts in the plugin's storage (`series.json`,
  through the SDK's `option_chains.SeriesTimes`); terms changed since are an
  adjustment, a new key valid from that day (`<OSI>:<date>:ADJ`); a series
  the lake already holds under another first valid time is taken as
  recorded, said once, and one asked under another underlying than its
  first is skipped and counted.
- Not here: mutual funds (Tradier documents them as not available); an
  index's option chain; greeks (the deployment computes its own); OCC's
  files.

## Trades and quotes, streamed

- **What is streamed** is what the lake keeps current: the listings under a
  standing want, of the live prices, the quotes or the trades, and nothing
  while there is none. A session is made with the token and the WebSocket
  opened with it; the events are each time and sale and each quote.
- **A trade's attributes** come from what Tradier documents: a print in the
  regular session with no flag may set every statistic; one before or after
  it is an extended-hours trade, counted in the volume only. Tradier does
  not document its flags, so a flag (or a correction) is kept as reported,
  its eligibilities not known, and counted for a person to map. No
  aggressor: Tradier never says which side took liquidity.
- **A cancel** is the trade's next version where it names a print recorded
  here by its sequence number; one naming no print recorded here is counted
  and not sent.
- **Reconnect.** A stream that breaks is opened again with a new session, a
  second later and then doubling to a minute, each wait jittered (the SDK's
  supervisor, from 0.14.0), and subscribed again from
  what is wanted. The gap between two sessions is not filled: Tradier's
  time and sales history names no print by its sequence number, so reading
  it again would record trades twice. Each reconnect is counted on the
  Connection page.
- **A restart's gap is not backfilled** either (contract v20 has a data
  plugin backfill a restart's gap from its source's history where the
  history allows): the lake delivers each standing want again to a plugin
  started anew and it streams again, but what was traded while it was
  stopped is not read, for the same reason. Datasets says so.
- **Streamed only:** a reader's range of trades is not Tradier's to answer,
  for the same reason, and is declined, not covered.
- **The suite.** Eight of its cases are not presented, each with why: a
  currency's rate and a crypto asset's price (kinds Tradier's stock data never
  publishes), the two about the side that took liquidity (a field,
  `Trade.aggressor`, Tradier never states), an odd lot (a characteristic no
  documented flag says), a restart's gap backfilled (above), and contract
  v22's two calendar cases: it dates each bar by the date Tradier states, and
  never reads a settlement calendar or asks for a settlement date.

**Instruments another source named.** The lake asks for a price by the
deployment's own instrument ID. An instrument known to the deployment only
by another source's identifiers -- a custodian's symbol and CUSIP, as the
book holds it -- is read from its record, priced under the listing's one
spelling, and Tradier's symbol is added to the record. Only a record
carrying no symbol is declined, not covered. On a runtime from before
contract 18 let a data plugin read an instrument's record, such an instrument is
declined, and the Datasets page says why.

## Tradier's terms, summarised

Not legal advice: read Tradier's own terms before relying on this.

- "Unless you are a Tradier Partner, Tradier APIs are entitled for **personal
  use only**."
- Market data goes only to **active Tradier Brokerage account holders**, and
  is **never redistributed** to anyone without one.
- An account holder's market data is real time and consolidated from every
  exchange, at no charge for API access, up to 120 requests a minute per
  token; the developer sandbox is delayed 15 minutes.

Each dataset describes these terms in words (`terms_and_pricing`, contract
30), shown on the Data sources page and the Datasets page; it declares no
licence. The deployment admin sets the licence there -- one person's, shown
and used by its holder, on these terms -- and the page warns when more than
one person can read a plugin entitled to a one-person dataset. Neither this plugin nor its documentation
says a deployment meets Tradier's terms: the licence records what the admin
entered.

## Entering the token

The plugin needs a Tradier Brokerage account's personal API access token;
for an individual it does not expire.

1. In your Tradier Brokerage account, open the **API** settings page and copy
   your access token.
2. In the deployment, open the plugin under **Manage**, then **Settings**.
3. Choose the **Environment**, the first setting: **Live**, Tradier's API
   with your brokerage account's token, or **Sandbox**, Tradier's developer
   sandbox (`sandbox.tradier.com`), for testing, whose data is delayed 15
   minutes and which does not stream; live prices are still kept current
   once a minute. It is Sandbox until a person chooses Live (from 0.8.0):
   neither an upgrade nor an Environment never saved turns the plugin
   Live. Then the one token, for the environment chosen: your
   brokerage account's API access token on Live, a developer sandbox token
   on Sandbox. The plugin's pages name it by the environment ("API access
   token" or "Sandbox access token") and say which environment the data
   comes from; the Settings form calls it **Access token**, saying it must
   match Environment. It is a secret setting: once saved it is never shown again,
   logged, put on a page or sent anywhere but Tradier. Until 0.3.0 the
   sandbox was a switch, `sandbox`. From 0.8.0 it is declared again, as a
   developer's setting, "Sandbox (the old way)", and read only while
   Environment is unset: a deployment that had it on runs on Sandbox, one
   that had it off on Live, and its token carries over, nothing re-entered.
   Once Environment is saved the old switch is not read. Environment being
   required, the dashboard names it as missing until it is saved once,
   though the plugin runs on the environment the switch said meanwhile.
4. Open **Connection**: under **Key** it says the mode (Live or Sandbox),
   whether the token is set (never its value), whether Tradier answered,
   and whether its quotes are real time; on the sandbox, "Tradier's
   developer sandbox: delayed 15 minutes, no streaming", and **Stream**
   says "Does not stream". With no token, "No key yet", linking to
   Settings. **Datasets** names the host asked.
5. On the deployment's **Data sources** page, license `daily`, `live`
   (Live's), `live_delayed` (the sandbox's), `options` and
   `options_delayed` (option chains, licensed apart) and `trades`, and
   entitle the plugins that read prices and chains.

The same token trades for connectivity: on **Live** your brokerage
account, real money; on **Sandbox** the developer sandbox's paper account,
simulated money.

## Trading at Tradier

With the `connectivity` role (granted by a deployment admin, as every role
is), the plugin is a desk's connection to Tradier:

1. A deployment admin makes the plugin available to the desk's `ems`, and
   the `ems`'s admin links it and maps a book account to an account's
   venue account code: its Tradier account number, as **Trading** lists
   each account the token reaches (`GET /user/profile`).
2. **Trading** (under Manage, the connectivity role's admin) says plainly
   which environment the account is in -- **Paper**, the developer
   sandbox's simulated money, or **Live** -- and each account. A new
   account is **read-only**: every placement on it is rejected
   `unsupported`, nothing sent, until the connectivity role's admin presses
   **Enable trading** (`enable_trading`, checked by
   `check_enable_trading`). Its catalogue is then published: `market` for
   the `day`; `limit`, `stop` and `stop_limit`, each `day` or `gtc`.
   Tradier's `pre` and `post` sessions have no counterpart among the
   contract's times in force, and Tradier takes no good-till-date order.
3. Each placement naming the instance is placed at Tradier as an equity
   order, under the symbol its instrument holds under `tradier`, with the
   placement's ID as the order's tag. An instrument named by its ticker
   alone, an equity or a fund, is looked up first (`GET /markets/lookup`):
   the one symbol Tradier lists equal to the ticker, on the exchange the
   venue master names by Tradier's code, is recorded on the instrument and
   sent. None equal, as for `BRK.B`, which Tradier lists as `BRK/B`, is
   rejected `unsupported`, saying why, until a person records Tradier's
   symbol on the instrument. Tradier streams no
   account's orders on its sandbox, so the plugin reads each account's
   orders every 5 seconds: a fill is the growth in the order's executed
   quantity, at the last fill's price as Tradier states it where the growth
   is that fill, inferred from the averages otherwise, derived to one ID
   however often it is read. Every fill carries the deployment's settlement
   date for it (Tradier states none), and waits for it rather than go with
   a guess.
4. A replace the desk asks for is Tradier's `PUT` of the order: its type,
   duration, limit and stop change, the order keeping its ID. Tradier never
   changes an order's quantity, so a replace asking one is rejected
   `unsupported`, nothing sent. A cancel is Tradier's `DELETE`.
5. A pause on the plugin, the account or All accounts holds new placements
   back; a stop also cancels at Tradier what it is working, each cancel
   reported naming the stop. A placement sent but not answered is asked
   about on the next read, by its tag, never sent again, across a restart
   too (`trading/sent.json` in the plugin's storage).

An order the account holder places in Tradier's own web app (contract 23)
is never recorded as an order: its fills are reported on no placement, the
venue account code, instrument, side and Tradier's order ID named, and wait
in the book unmatched until the desk's `ems` accepts them or answers them
DK. Tradier takes no execution acknowledgement, so it is told nothing
either way (the catalogue's `execution_acknowledgement` is none). Once
accepted, the order's later fills go on the placement the accept created.
Only fills after the plugin first watched the account are reported: an
order filled before then is the account's history, which its opening
balance holds. Every exchange that places, changes or cancels is kept as a
raw record of the `trading` kind (seven years by default, an admin's
setting, archived, kept or deleted past it), and each read under
`responses` (30 days); **Raw records** (Open and View) follows a fact's
reference to the record, for a person who may read the account.

What Tradier never states, the plugin does not invent: a fill's place of
execution, a locate, a fee charged on any order, and a bust or correction
(its order statuses have none). The connectivity suite marks those cases
not presented, with why, as it marks a value-date roll; every other case
passes.

## The accounts at Tradier

With the `custody` role (from 0.7.0), the plugin reads each account the
token reaches every **Read every** (300 seconds by default; **Stale after**,
36 hours, says how long it may go unanswered before an account is reported
stale), from `/user/profile`, and each account's `/balances`, `/positions`,
`/history` and this session's `/orders`, with `/markets/quotes` for a
holding's kind; each answer a raw record first:

1. **Account currency** (Settings, the SDK's `account_currency`): Tradier
   states no currency for any holding or amount, so the plugin's admin
   supplies each linked account's, or one for every account. Every amount
   then carries it with its provenance, supplied by that person; until a
   row covers an account, its statements and activity are not reported.
2. A deployment admin grants the plugin the accounts it may link to; its
   admin links each Tradier account to one of them on **Account links**
   (under Manage), or, a deployment admin, to a new account created in one
   step. Nothing is reported for an account nothing links.
3. Each read reports each account's kind (an IRA's classification a
   retirement account; `cash`, `margin` and `pdt` by its type), its sync
   state (current, needs sign-in when Tradier refuses the token, disabled
   when it says the account is closed, stale), and a statement as of the day
   in New York: a row per position, its average cost the cost basis over
   the quantity, and the cash. Tradier states no settled quantity: each fill
   not yet settled (its history's trades, updated nightly, and this
   session's filled orders) is pending on the deployment's settlement date
   for it, and the statement waits while one has none.
4. Its history: trades, dividends, interest, fees, taxes, journals,
   deposits and withdrawals by ACH, wire or check, transfers, any other
   type kept as reported, each given a derived ID (Tradier gives an event
   none). **Statements** and **History** (Open and View) show them to a
   person who may read the linked account; a raw record kept under
   `activity` (seven years by default).

The custody suite passes but for the cases Tradier never presents, each
marked not presented with why (a connection late by design or holdings not
served, a money market fund counted in cash, a reinvestment, a split or
other corporate action, a plan's own fund code, a calendar's days);
`currency-not-stated` and `resolve-gives-the-currency-with-its-provenance`
pass on the supplied currency, each resolve carrying its provenance, as the
product owner ruled (2026-10-13).

**Tradier's developer sandbox serves no account history** (its history is
updated nightly, and only on live accounts), so custody reads an
account's activity live only.

**The sandbox run is the product owner's, by hand.** The tests and the e2e
trade with a simulated brokerage (src/tradier/synthetic_broker.py) and never
reach Tradier's sandbox or live brokerage API.

## Checking it live

The live check is the account holder's own, with their own token, on their
own machine; CI never runs it.

1. `make live` asks for the token at a prompt that does not echo, and hands
   it to a container on its standard input. It prints whether Tradier
   answered, a week of SPY's and BRK/B's closes, their quotes with their sizes
   as Tradier states them (in hundreds), twenty seconds of Tradier's stream
   for them (the flags and sessions its time and sales carried), and
   `key_in_raw_records: false`; never the token. What Tradier answered stays in `recordings/`, which git
   ignores. `make live SANDBOX=1` asks the sandbox with a developer sandbox
   token instead.
2. `make e2e-recorded RECORDED=recordings/<when>` replays that recording
   through the e2e on core's plugin harness.
3. On a development deployment, with the plugin launched and the token
   entered (above): Connection's Mode says **Live**, the Summary's
   Connection figure **Answering**, quotes real time; after a
   reader asks for a close, Datasets counts it recorded; after a reader asks
   for a listing's latest quote, Connection's **Stream** says it streams that
   listing, and Datasets counts its trades and quotes.

## Building it

    make ci-local        lint, the tests (the SDK's data, custody and connectivity suites among them), meridian plugin check, the image, and the e2e
    make e2e             the plugin on core's plugin harness, on sample data, with no token (e2e/run.py), the order path, custody and a reconciliation among it (e2e/orders.py)
    make preview         the pages on sample data, for a browser beside the kit
    make install-hooks   push runs ci-local first

Everything runs in containers; the host needs Docker and Python 3 for the
e2e's runner. `docs/` is the plugin's documentation, a draft.

## Licence

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE). Ideas and bug
reports are welcome as issues; see [CONTRIBUTING.md](CONTRIBUTING.md).
