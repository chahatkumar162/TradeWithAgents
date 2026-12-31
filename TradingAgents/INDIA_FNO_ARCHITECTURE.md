# India F&O Platform: Architecture (HLD and LLD)

Last updated: 2026-12-09. Companion to [INDIA_FNO_ROADMAP.md](INDIA_FNO_ROADMAP.md); phase numbers below refer to that roadmap.

Status: the deterministic market/analysis platform, API service and first Phase 38 web surfaces are implemented. Dhan remains the first market provider and live-feed adapter; Upstox is an implemented read-only REST alternative for candles and derivatives. Yahoo supplies free historical/cross-market context, NSE supplies participant reports, and FRED supplies optional macro observations. Remaining work is mainly live-provider verification, unfinished web surfaces and later phases 36-37. Items marked **proposal** still need confirmation.

## 1. Goals and Principles

The final product is a web app for one user (personal use first) that shows live and historical Indian market data, deterministic analysis, sentiment and agent discussions, for NSE, BSE and MCX spot, futures and options. It is analysis only: no order placement.

1. **One evidence layer.** All data lands in Postgres with `source`, exchange time and receive time. The CLI, the existing TradingAgents graph, the live agents and the web app all read the same evidence, so they cannot disagree on numbers.
2. **Code computes, LLMs explain.** Indicators, levels, patterns, OI and Greeks checks are deterministic code. Agents discuss structured evidence and cite it; they never read raw candles to "see" patterns.
3. **Point in time.** Every read takes an "as of" time, so batch runs, replay and backtests have no lookahead.
4. **Swappable provider.** Dhan, Upstox and Yahoo adapters sit behind normalized models. F&O capture selects one primary and falls back sequentially only when the primary has no coverage; canonical market rows are not duplicated across sources.
5. **Predictions are scenarios, not promises.** Outputs are ratings, scenarios, invalidation levels and evidence. Trust in a pattern comes from the scoreboard's measured outcomes and sample sizes, never from an invented probability.

## 2. Existing Codebase: Role in the Final Product

Verified by reading the code on 2026-10-29.

| Existing component | Where | Role in the final product | Change needed (phase) |
| --- | --- | --- | --- |
| CLI (`analyze`, `backtest`, `login`, `dhan-check`, `dhan-resolve`) | `cli/main.py`, `cli/run.py` | Developer and ops entry point; same engines the web app uses | New commands per phase |
| Batch agent graph: 4 analysts, bull/bear researchers, research manager, trader, 3 risk debaters, portfolio manager (5-tier rating) | `tradingagents/graph/`, `tradingagents/agents/` | "Deep analysis" of one instrument as of a date; run from the CLI or as a job from the web app | New analysts and report wiring (28) |
| Market Analyst and its tools | `agents/analysts/market_analyst.py`, `agents/tools.py` | Technical commentary on Indian instruments | Reads candles from Postgres via a new vendor (8) |
| News Analyst | `agents/analysts/news_analyst.py` | India and global news and macro context for the instrument and the optional focus question | Today its `global_news_queries` default is US/Europe topics and its macro tool is FRED only; gets the news-scope tool and an Indian macro tool (25-28), India news profile (29) |
| Sentiment Analyst (`get_news` plus StockTwits and Reddit, optional TypeSafe Jev screen) | `agents/analysts/sentiment_analyst.py` | India and global sentiment view | Its social sources are US-centric (r/wallstreetbets, r/stocks) and not point-in-time; reads the news store's India and global sentiment first, social feeds at low weight (26, 28) |
| Fundamentals Analyst | `agents/analysts/fundamentals_analyst.py` | Stock fundamentals | SEC EDGAR is US-only and yfinance is partial for India; NSE/BSE filings for Indian stocks where available, skipped with a stated reason for indices and pure F&O views (28) |
| Vendor router (explicit vendor chain, typed no-data and unavailable errors) | `dataflows/router.py`, `dataflows/errors.py` | The single way agents get data | `postgres` vendor added (8): prices, indicators and the verified snapshot from stored daily candles |
| Run-isolated config, `trade_date` cutoffs | `dataflows/config.py`, `default_config.py` | Point-in-time reads | India config profile (29) |
| LLM client factory | `llm_clients/factory.py` | Shared by batch and live agents | None |
| Memory log (markdown file) and settlement (calls yfinance closes directly) | `memory/log.py`, `memory/settlement.py` | Learning from past decisions | Settlement reads Postgres; log mirrored to Postgres (29) |
| Checkpointer (SQLite) | `graph/checkpointer.py` | Resume a crashed batch run | Keep as is |
| Backtest (decision-quality grid) | `backtest.py` | Measures whether added context helps | With/without A/B on stored data (36) |
| Reports (markdown and HTML) | `reporting.py`, `report_html.py` | Saved reports, shown in the web app | Index reports in Postgres (31) |
| Portfolio context (generic signed quantity) | `portfolio.py` | Position-aware analysis | Derivatives-aware positions (29) |
| Dhan connection check and instrument resolver | `dataflows/vendors/dhan.py`, `dhan_instruments.py` | Credentials, entitlement, contract lookup | Done (1-2) |

## 3. HLD: System Context and Components

```mermaid
flowchart LR
    subgraph SRC["External sources"]
        DHAN_REST["Dhan REST<br/>candles, option chain, quotes"]
        DHAN_WS["Dhan WebSocket<br/>live feed"]
        DHAN_CSV["Dhan instrument CSV"]
        NSE_REP["NSE and BSE official reports<br/>participants, bhavcopy, index weights"]
        NEWS_SRC["News sources<br/>official announcements, RSS, search discovery"]
        MACRO["Macro and cross-market<br/>FRED, RBI, global feeds"]
        LLM_API["LLM provider"]
    end

    subgraph ING["Ingestion workers"]
        PROV["Provider interface<br/>Dhan adapter"]
        BACKFILL["Historical backfill"]
        FEED["Live feed client<br/>reconnect, stale checks"]
        CHAINPOLL["Option chain poller"]
        CTXJOBS["Context jobs<br/>reports, news, macro"]
    end

    subgraph PROC["Real-time processing"]
        CANDLE["Candle engine<br/>1s to 1m to 60m, daily to max"]
        FEAT["Indicators and levels"]
        PATT["Pattern detectors<br/>spot, futures, option premium"]
        OPTAN["Options analytics<br/>shortlist, OI and IV, risk"]
        SENT["News and sentiment scoring"]
        SCORE["Pattern scoreboard"]
    end

    subgraph INTEL["Agent intelligence"]
        MON["Monitor agent<br/>event triage"]
        PANEL["Expert panel<br/>skeptic, moderator"]
        BATCH["TradingAgents batch graph<br/>analysts, debates, rating"]
        TOOLS["Shared evidence tools"]
    end

    subgraph STORE["Postgres"]
        REF[("ref")]
        MKT[("market")]
        ANA[("analysis")]
        AGT[("agents")]
        OPS[("ops")]
    end

    subgraph SERVE["Serving"]
        API["API service<br/>REST and WebSocket"]
        WEB["Web app<br/>charts, chain, news, discussions"]
        CLI["CLI and saved reports"]
    end

    DHAN_CSV --> PROV
    DHAN_REST --> PROV
    DHAN_WS --> PROV
    PROV --> BACKFILL
    PROV --> FEED
    PROV --> CHAINPOLL
    NSE_REP --> CTXJOBS
    NEWS_SRC --> CTXJOBS
    MACRO --> CTXJOBS

    BACKFILL --> MKT
    FEED --> CANDLE
    FEED --> MKT
    CHAINPOLL --> MKT
    CTXJOBS --> ANA
    PROV --> REF

    CANDLE --> MKT
    CANDLE --> FEAT
    FEAT --> PATT
    MKT --> OPTAN
    PATT --> ANA
    OPTAN --> ANA
    CTXJOBS --> SENT
    SENT --> ANA
    ANA --> SCORE
    MKT --> SCORE
    SCORE --> ANA

    ANA --> MON
    MON --> PANEL
    PANEL --> AGT
    TOOLS --> MKT
    TOOLS --> ANA
    PANEL --> TOOLS
    BATCH --> TOOLS
    BATCH --> AGT
    MON --> LLM_API
    PANEL --> LLM_API
    BATCH --> LLM_API

    REF --> API
    MKT --> API
    ANA --> API
    AGT --> API
    OPS --> API
    API --> WEB
    CLI --> BATCH
    API --> BATCH
```

### Component responsibilities

| Layer | Responsibility | Key rules |
| --- | --- | --- |
| Ingestion | Fetch and normalise data from providers and public sources | Respect rate limits; store `source`, exchange and receive time; mark gaps, never fill them silently |
| Storage | Postgres with one schema per domain | Idempotent upserts; daily partitions for ticks, OI updates and option-chain snapshots (chain partitions are kept out of pruning); versioned migrations |
| Processing | Candles, indicators, levels, patterns, options analytics, sentiment, scoreboard | Deterministic and versioned; closed candles only; no future leakage |
| Intelligence | Monitor agent, expert panel, batch TradingAgents graph | Read evidence through shared tools; cite evidence; abstain on missing data; LLM budget and cooldowns |
| Serving | API service, web app, CLI | Web app reads only through the API; market data is read-only |
| Ops | Calendar scheduler, token refresh, health, backups, alerts | Freshness alerts when data stops |

## 4. HLD: Real-Time Data Flow

```mermaid
sequenceDiagram
    participant WS as Dhan WebSocket
    participant FC as Feed client
    participant CE as Candle engine
    participant DB as Postgres
    participant PD as Pattern detectors
    participant MA as Monitor agent
    participant EP as Expert panel
    participant API as API service
    participant UI as Web app

    WS->>FC: binary packet
    FC->>FC: decode, attach receive time, drop stale ticks
    FC->>DB: insert tick batch into market.tick
    FC->>CE: tick
    CE->>DB: upsert open candle, close candle at boundary
    CE->>DB: NOTIFY candle_closed
    DB-->>API: candle_closed
    API-->>UI: push candle update
    CE->>PD: closed candle
    PD->>DB: insert analysis.pattern_event
    PD->>DB: NOTIFY pattern_event
    DB-->>API: pattern_event
    API-->>UI: push pattern overlay
    DB-->>MA: pattern_event
    MA->>MA: dedupe, confluence, cooldown, budget
    MA->>EP: open discussion for selected event
    EP->>DB: read evidence through tools
    EP->>DB: insert agents.discussion and messages
    EP->>DB: NOTIFY discussion_done
    DB-->>API: discussion_done
    API-->>UI: push discussion summary
```

The live UI gets throttled per-instrument updates (closed candles and at most one price snapshot per instrument per second), not every raw tick.

## 5. LLD: Package Layout (as implemented)

```text
tradingagents/
  dataflows/vendors/
    dhan.py               # connection check (done)
    dhan_instruments.py   # instrument master (done)
    dhan_market.py        # candles, expiries, option chain fetch and parsing (4); stored in 6 and 18
    dhan_feed.py          # WebSocket client and binary decoder (9)
    upstox.py             # read-only v2/v3 REST candles, contracts, chain, quotes, Greeks, OI and flows
    postgres.py           # store-backed vendor for the router (8)
    news_feed.py          # RSS and Atom fetch with timeout and 5 MB limit; no URL in errors (25)
    yahoo/cross_market.py # end-of-day closes for cross-market series, with retry (27)
  market/
    models.py             # Instrument, Candle, Tick, OptionQuote, ChainSnapshot, Interval (4, done)
    provider.py           # MarketDataProvider protocol (4, done)
    calendar.py           # trading days, sessions; calendars/<year>.toml (5, done)
    aggregate.py          # timeframe aggregation, computed on read (7, done)
    validate.py           # candle checks against the calendar (6, done)
    backfill.py           # chunked, resumable candle backfill (6, done)
    chain_quality.py      # option spreads, sanity flags, strike window (18)
    constituents.py       # official index weights CSV and effective periods (23)
    participants.py       # official participant open interest and cash activity CSVs (24)
    macro.py              # official macro release CSV parser, four series (27)
    cross_market.py       # cross-market series registry (27)
  store/
    db.py                 # connection pool, transactions (3)
    migrations/           # versioned SQL (3)
    repos/                # one repository per schema (3+)
    news.py               # analysis.news_item: store once per link; as-of reads (25)
    macro.py              # macro releases, all-or-nothing load and release-date reads (27)
    cross_market.py       # daily closes, refuse a different close for a stored day (27)
    monitor.py            # monitor decision ledger (32)
    discussions.py        # panel discussion messages (33)
    watchlist.py          # ops.watchlist: watched instrument and timeframes (34)
    alerts.py             # ops.alert: raise, close and list alerts (34)
    pipeline.py           # provider-run attempts, calculation snapshots and retention
    candles.py            # canonical candle identity and source-priority upsert
    chains.py             # source-agnostic latest chain reads and normalized-content dedup hash
  services/               # use cases the CLI and the API share
    fno_provider.py       # primary Dhan/Upstox selection and sequential fallback
    provider_jobs.py      # tracked provider attempts and persisted calculations
    fno_scheduler.py      # market-hours F&O capture for the configured provider
    yahoo_scheduler.py    # EOD watchlist and cross-market sync
    participant_scheduler.py # official NSE participant reports
    fred_scheduler.py     # optional FRED observations
    dashboard.py          # backend-owned overview calculations
  live/
    candle_engine.py      # tick to candles (10)
    recorder.py           # ingestion runner and health (10)
    bus.py                # LISTEN/NOTIFY publish and subscribe (10)
    scheduler.py          # calendar-driven start and stop (12)
  analysis/
    indicators.py         # (13)
    levels.py             # (14)
    patterns/             # registry.py and one module per detector (15-16, 20)
    futures.py            # basis and price/OI (17)
    options.py            # shortlist rules (19)
    oi_iv.py              # OI concentration, build-up and ATM IV context (22)
    risk.py               # premium risk and scenario repricing (21)
    option_chart.py       # premium pattern events against the underlying's (20)
    heavyweights.py       # constituent contributions and breadth, pure (23)
    heavyweights_snapshot.py # stored candles and weights for breadth (23)
    participants.py       # net positions per bucket and day-on-day change, pure (24)
    macro.py              # point-in-time macro readings, pure (27)
    cross_market.py       # point-in-time cross-market readings with freshness label, pure (27)
    scoreboard.py         # (30)
    panel.py              # experts, skeptic and moderator in two capped rounds; pure (33)
    monitor.py            # triage of stored pattern events; pure (32)
    monitor_snapshot.py   # monitor run: triage, panel discussions, ledger (33)
    alerts.py             # watchlist alert rules: raise, invalidate, withdraw, freshness; pure (34)
    alert_scan.py         # scheduled scan: refresh events, check freshness, write alerts (34)
  context/
    news.py               # feed parsing, canonical link, keyword tags; pure (25)
    sentiment.py          # per-entity sentiment labels, pure (26)
  agents/
    analysts/derivatives_analyst.py, pattern_analyst.py                     # (28)
    tools.py              # new evidence tools (28)
    panel_evidence.py     # reads each expert's stored evidence at run time (33)
api/
  main.py                 # FastAPI app and scheduler lifecycle (35)
  v1/                     # instruments, derivatives, dashboard, reports, jobs, health and data endpoints
  schemas/                # typed REST contracts, including the Upstox provider enum
web/
  src/pages/              # overview, instrument, derivatives, alerts, scoreboard and agents
  src/components/PriceChart.tsx # interactive Lightweight Charts wrapper
  src/data/real.ts        # API adapter; consumes backend-computed indicators and levels
```

Only `dataflows/` imports vendor libraries, matching the existing `tests/test_layering.py` rule.

## 6. LLD: Provider Interface and Domain Models

```mermaid
classDiagram
    class MarketDataProvider {
        <<interface>>
        +name str
        +instruments(day) list~Instrument~
        +candles(instrument, interval, start, end) list~Candle~
        +expiries(underlying) list~date~
        +option_chain(underlying, expiry) ChainSnapshot
        +stream(instruments, mode) AsyncIterator~Tick~
    }
    class DhanProvider {
        +check_connection() DhanConnectionStatus
    }
    class Instrument {
        +security_id str
        +exchange_segment str
        +instrument str
        +symbol str
        +underlying_symbol str
        +lot_size int
        +expiry date
        +strike float
        +option_type str
    }
    class Candle {
        +instrument_id int
        +interval str
        +ts_start datetime
        +open float
        +high float
        +low float
        +close float
        +volume int
        +oi int
        +source str
        +is_complete bool
    }
    class Tick {
        +instrument_id int
        +exchange_ts datetime
        +received_ts datetime
        +ltp float
        +volume int
        +oi int
        +bid float
        +ask float
        +source str
    }
    class ChainSnapshot {
        +underlying_id int
        +expiry date
        +captured_ts datetime
        +spot float
        +quotes list~OptionQuote~
        +source str
    }
    class OptionQuote {
        +strike float
        +option_type str
        +ltp float
        +bid float
        +ask float
        +volume int
        +oi int
        +prev_oi int
        +iv float
        +delta float
        +gamma float
        +theta float
        +vega float
    }
    class PatternEvent {
        +pattern str
        +instrument_id int
        +interval str
        +confirmed_ts datetime
        +direction str
        +invalidation float
        +evidence json
        +rule_version str
    }
    MarketDataProvider <|.. DhanProvider
    MarketDataProvider --> Instrument
    MarketDataProvider --> Candle
    MarketDataProvider --> Tick
    MarketDataProvider --> ChainSnapshot
    ChainSnapshot "1" o-- "many" OptionQuote
    PatternEvent --> Candle : evidence
```

## 7. LLD: Postgres Data Model

```mermaid
erDiagram
    REF_INSTRUMENT ||--o{ MARKET_CANDLE : has
    REF_INSTRUMENT ||--o{ MARKET_TICK : has
    REF_INSTRUMENT ||--o{ MARKET_CHAIN_SNAPSHOT : underlying
    MARKET_CHAIN_SNAPSHOT ||--o{ MARKET_CHAIN_QUOTE : contains
    REF_INSTRUMENT ||--o{ ANALYSIS_PATTERN_EVENT : on
    ANALYSIS_PATTERN_EVENT ||--o{ ANALYSIS_PATTERN_OUTCOME : measured_by
    ANALYSIS_PATTERN_EVENT ||--o{ AGENTS_DISCUSSION : triggers
    AGENTS_DISCUSSION ||--o{ AGENTS_MESSAGE : contains
    AGENTS_MESSAGE ||--o{ AGENTS_EVIDENCE_REF : cites
    REF_INSTRUMENT ||--o{ AGENTS_ANALYSIS_RUN : analysed_in
    ANALYSIS_NEWS_ITEM ||--o{ ANALYSIS_SENTIMENT : scored_as
    OPS_FEED_SESSION ||--o{ OPS_GAP : records

    REF_INSTRUMENT {
        bigint id PK
        text source
        text security_id
        text exchange_segment
        text instrument
        text symbol
        text underlying_symbol
        int lot_size
        date expiry
        numeric strike
        text option_type
        date valid_from
        date valid_to
    }
    REF_TRADING_SESSION {
        date day PK
        text exchange PK
        timestamptz opens
        timestamptz closes
        text kind
    }
    REF_INDEX_WEIGHT {
        bigint id PK
        text index_symbol
        text symbol
        numeric weight_pct
        date effective_from
        date effective_to
        text source
        text reference
    }
    MARKET_PARTICIPANT_OI {
        date trade_date PK
        text category PK
        text bucket PK
        bigint long_contracts
        bigint short_contracts
        text source
        text reference
        timestamptz loaded_at
    }
    MARKET_PARTICIPANT_CASH {
        date trade_date PK
        text category PK
        numeric buy_value_cr
        numeric sell_value_cr
        numeric net_value_cr
        text source
        text reference
        timestamptz loaded_at
    }
    MARKET_CANDLE {
        bigint instrument_id FK
        text interval
        timestamptz ts_start
        numeric open
        numeric high
        numeric low
        numeric close
        bigint volume
        bigint oi
        text source
        bool is_complete
    }
    MARKET_TICK {
        bigint instrument_id FK
        timestamptz exchange_ts
        timestamptz received_ts
        numeric ltp
        bigint volume
        bigint oi
        numeric bid
        numeric ask
        text source
    }
    MARKET_CHAIN_SNAPSHOT {
        bigint id PK
        bigint underlying_id FK
        date expiry
        timestamptz captured_ts
        numeric spot
        text source
    }
    MARKET_CHAIN_QUOTE {
        bigint snapshot_id FK
        numeric strike
        text option_type
        numeric ltp
        bigint oi
        bigint prev_oi
        numeric iv
        numeric delta
        numeric gamma
        numeric theta
        numeric vega
    }
    ANALYSIS_PATTERN_EVENT {
        bigint id PK
        bigint instrument_id FK
        text pattern
        text interval
        timestamptz confirmed_ts
        text direction
        numeric invalidation
        jsonb evidence
        text rule_version
    }
    ANALYSIS_PATTERN_OUTCOME {
        bigint event_id FK
        text horizon
        numeric return_pct
        bool invalidated
    }
    ANALYSIS_NEWS_ITEM {
        bigint id PK
        text url
        text title
        text source
        timestamptz published_ts
        timestamptz retrieved_ts
        text dedupe_key
        text region
        jsonb entities
        jsonb tags
        text rule_version
    }
    ANALYSIS_SENTIMENT {
        bigint news_id FK
        text entity
        text region
        text horizon
        numeric score
        text model_version
    }
    AGENTS_ANALYSIS_RUN {
        bigint id PK
        bigint instrument_id FK
        date as_of
        text status
        text rating
        text report_path
    }
    AGENTS_DISCUSSION {
        bigint id PK
        bigint event_id FK
        timestamptz started_ts
        text summary
        text outcome
    }
    AGENTS_MESSAGE {
        bigint id PK
        bigint discussion_id FK
        text role
        text content
    }
    AGENTS_EVIDENCE_REF {
        bigint message_id FK
        text kind
        text ref
    }
    OPS_FEED_SESSION {
        bigint id PK
        timestamptz started_ts
        timestamptz ended_ts
        int instruments
    }
    OPS_GAP {
        bigint session_id FK
        bigint instrument_id
        timestamptz gap_start
        timestamptz gap_end
        text reason
    }
```

Partitioning: `market.tick` and `market.oi_update` are range-partitioned by receive time, one partition per India day; `market.chain_snapshot` and `market.chain_quote` are range-partitioned by capture time, one partition per India day (migration 0009, named `_YYYYMMDD`). They are not in the tick and OI partition list, so `feed-prune` never deletes chain history. Candle primary key is `(instrument_id, interval, ts_start)`. Instrument rows keep `valid_from` and `valid_to` because Dhan security IDs and lot sizes change over time. `ref.index_weight` is an ordinary table (not partitioned): a new rebalance closes the open rows and adds new ones, and history is never deleted.

## 8. LLD: Batch Analysis from the Web App

```mermaid
sequenceDiagram
    participant UI as Web app
    participant API as API service
    participant JOB as Analysis job worker
    participant G as TradingAgents graph
    participant T as Evidence tools
    participant R as Vendor router
    participant DB as Postgres
    participant L as LLM provider

    UI->>API: POST analysis run for instrument and as-of date
    API->>DB: insert agents.analysis_run as queued
    API-->>UI: run id
    JOB->>DB: claim queued run
    JOB->>G: stream_run with instrument and date
    G->>T: tool calls from analysts
    T->>R: route_to_vendor
    R->>DB: postgres vendor reads candles as of date
    T->>DB: pattern events, chain, OI, news as of date
    G->>L: analyst, debate and manager prompts
    G-->>JOB: streamed node outputs
    JOB->>DB: progress rows and NOTIFY run_progress
    DB-->>API: run_progress
    API-->>UI: push progress
    JOB->>DB: final rating, reports, mark done
    API-->>UI: push run done with report links
```

## 9. LLD: Monitor Agent and Expert Panel

```mermaid
flowchart TD
    EV["New pattern_event"] --> DEDUP{"Duplicate or<br/>in cooldown?"}
    DEDUP -- yes --> DROP["Log and skip"]
    DEDUP -- no --> CONF["Gather confluence<br/>other timeframes, futures, OI, IV, news"]
    CONF --> BUDGET{"Daily LLM budget<br/>left?"}
    BUDGET -- no --> QUEUE["Store as pending,<br/>show without discussion"]
    BUDGET -- yes --> OPEN["Open discussion"]
    OPEN --> TECH["Technical expert<br/>candles, levels"]
    OPEN --> OPT["Options expert<br/>chain, OI, IV, Greeks"]
    OPEN --> VOL["Volatility and risk expert<br/>VIX, scenarios"]
    OPEN --> NEWSX["News and macro expert<br/>news, sentiment, cross-market"]
    TECH --> SKEP["Skeptic<br/>argues against"]
    OPT --> SKEP
    VOL --> SKEP
    NEWSX --> SKEP
    SKEP --> MOD["Moderator<br/>capped rounds"]
    MOD --> OUT["Structured summary<br/>scenario, invalidation, evidence refs, unknowns, or abstain"]
    OUT --> SAVE["agents.discussion and messages"]
    SAVE --> PUSH["NOTIFY to API and web app"]
```

Each expert gets only its own evidence tools, so the panel does not collapse into one view. The panel uses the same tools and LLM client factory as the batch graph.

### As built in Phase 33

- `analysis/panel.py` (pure) runs two capped rounds. Round 1: each active expert's opinion, then the skeptic's challenge. Round 2: each active expert's answer, then the moderator's summary. With four active experts that is 10 LLM calls at most. Experts and skeptic use the `quick` tier; the moderator uses `deep`.
- Experts as built: technical (pattern events, swing levels), options (option-chain summary, participant flows), volatility and risk (OI/IV context, cross-market), news and macro (news scope, Indian macro). `agents/panel_evidence.py` gives each expert only its own tools. Chart and chain reads take the run time as `at`; day-level reads use the IST day of the run.
- Abstains when fewer than 2 experts have stored evidence (`MIN_EXPERTS`), and states the shortfall. An abstained event takes no discussion, budget or cooldown.
- Budget: each discussion counts once against the daily budget of 10 per IST day, across instruments (`DAILY_BUDGET`). The panel replaces the Phase 32 single note; the moderator's summary is stored as the note.
- Storage (migration 0017): `agents.monitor_decision` gains the `abstained` outcome; `agents.discussion_message` holds rounds 1 and 2 for six roles (four experts, skeptic, moderator). A failed discussion stores no messages and records only the error class.
- Prompts are the panel's own, not the batch graph's; the evidence tools and LLM client factory are shared. Output is analysis only, with no trade instructions.

## 9a. LLD: News Scope (India and Global, by Request)

```mermaid
flowchart TD
    REQ["Request<br/>instrument, as-of time, optional focus question"] --> KIND{"Instrument type"}
    KIND --> IDX["Index<br/>top constituents by weight, sectors"]
    KIND --> STK["Stock<br/>company, sector, peers"]
    KIND --> COM["Commodity<br/>for example MCX crude"]
    KIND --> VOL["India VIX or currency"]
    IDX --> TOP["Topic set, versioned"]
    STK --> TOP
    COM --> TOP
    VOL --> TOP
    FOCUS["Focus question topics"] --> TOP
    TOP --> INQ["India topics"]
    TOP --> GLQ["Global topics"]
    INQ --> STORE[("analysis.news_item<br/>published before as-of")]
    GLQ --> STORE
    STORE --> RANK["Rank, dedupe, cap per region"]
    RANK --> SENTI["Sentiment per entity<br/>India and global kept separate"]
    SENTI --> OUT["News evidence pack<br/>links, times, region, sentiment, conflicts"]
    OUT --> NA["News Analyst"]
    OUT --> SA["Sentiment Analyst"]
    OUT --> NX["Expert panel: news and macro expert"]
    OUT --> WEBN["Web app news panel"]
```

Default topic mapping (proposal; the built defaults are the tables in `context/scope.py`, see As built in Phase 26):

| Instrument | India topics | Global topics |
| --- | --- | --- |
| Nifty, Sensex | RBI policy, budget and fiscal, FII and DII flows, GDP, CPI, top constituents' results, elections and policy | Fed, US yields and dollar, crude, China, global risk and geopolitics |
| Bank Nifty, bank stocks | RBI policy and liquidity, credit growth, asset quality, bank results, regulatory actions | Fed and global rates |
| IT stocks | Company results, deals, rupee | US economy and tech spending, Nasdaq, visa and outsourcing policy |
| Oil and gas stocks, MCX crude | Fuel pricing and taxes, OMC policy, rupee | OPEC+, inventories, Brent and WTI, Middle East |
| Metal stocks | Duties and policy | China demand, LME prices, tariffs |
| India VIX | Events: budget, RBI, elections, results season | Global volatility events |
| Any instrument with a focus question | Topics from the question | Topics from the question |

All three LLM consumers and the web app call the same resolver, so the news evidence never differs between batch and live analysis.

### As built in Phase 26

- `context/scope.py` (`RULE_VERSION` v1, pure) resolves the request. Topic defaults per instrument type and region, the `FOCUS_WORDS` table and the constituent rule are fixed tables in that module, so the same request always gives the same topics. Only the `TOP_CONSTITUENTS` (5) heaviest constituents of an index are used, and only the weights stored for the IST day of the as-of time. An unknown focus word is named, not guessed.
- `select` keeps items published and retrieved by the as-of time and published within the horizon, drops items that match no topic, and deduplicates by region and normalized headline (earliest kept). Within a region the order is score first, then recency.
- `context/sentiment.py` (`RULE_VERSION` v1, pure) labels each headline positive, negative or neutral by distinct whole-word matches in fixed word lists. It counts per entity within each region. India and global are never combined. A `conflicting` flag marks an entity with both positive and negative headlines in the horizon, and up to 5 source links are kept per entity.
- `store/news.py` `recent_items` gains a `since` lower bound for the horizon (no migration).
- CLI `news-scope` reads the database only. Social feeds (StockTwits, Reddit) are not included in this version.

### As built in Phase 27

- `market/macro.py` parses one official CSV per load, with header `series,period,value,released_on`, for four series: the RBI repo rate, CPI headline inflation year on year, real GDP growth year on year and the 10-year G-sec yield. The meaning of `period` is fixed per series: effective date, month end, quarter end and trading date. Nothing is fetched, rounded or inferred, and a bad row is refused with its line number.
- Migration 0013 adds `market.macro_release` and `market.cross_market_close`. Each macro figure keeps its `released_on` date and each close its trade date, so a point-in-time read uses only what was known at the time.
- `store/macro.py` `load_macro` is all-or-nothing. An identical row is counted as unchanged. A different figure for a stored series, period and release date is refused, and nothing is stored. A revision is a new row with a later release date. `read_macro(released_before=...)` filters by release date.
- `analysis/macro.py` (`RULE_VERSION` v1, pure) uses a release only from the day after its `released_on`, because the file gives a date and not a time. For each series it shows the latest period known and that period's latest revision known by then, with its age in days and the number of revisions. A series with nothing known is listed as missing.
- `market/cross_market.py` lists four end-of-day series: Nasdaq Composite (`nasdaq_composite`), WTI and Brent front month (`crude_wti`, `crude_brent`) and USD in rupees (`usd_inr`). India VIX stays in the candle store, the US 10-year yield stays with the FRED tool, and GIFT Nifty has no verified source, so none of them is added. Every series keeps `coverage_verified` False until the live check confirms it.
- `dataflows/vendors/yahoo/cross_market.py` fetches daily closes (`^IXIC`, `CL=F`, `BZ=F`, `INR=X`) with the shared retry. Front-month crude is a continuous contract, so a roll can move the close by the spread between two contracts. The live check looks for that jump.
- `analysis/cross_market.py` (`RULE_VERSION` v1, pure) uses a close only from the day after its trade date, because a foreign close can be published after the Indian as-of time. Status is `current` when the latest close is at most `MAX_LAG_DAYS` (4) calendar days older than the as-of day, `stale` when older, and `none` when nothing is known. The change is the latest close against the close before it, both known at the as-of time. Two different closes on one date are refused.
- `store/cross_market.py` `load_closes` refuses a different close for a stored day and reuses the `LoadReport` of the macro store. `read_closes(trade_before=...)` filters by trade date.
- CLI: `macro-load`, `macro-show [--as-of]`, `cross-market-show [--as-of]` (database only), and `cross-market-fetch [--days]` (Yahoo, default 10 days ending two days ago IST, so only finished sessions are stored). `cross-market-fetch` is the only network command in this phase. It was added beyond the approved list.
- Tests: 63 unit (macro parser, macro and cross-market analysis, cross-market registry, Yahoo fetch, CLI without a database) and 18 integration tests on Postgres (`-m integration`). The integration tests cover the new tables, all-or-nothing loads, release-day cutoffs, revisions, the current and stale labels, the IST fetch window, and a failing Yahoo series that stores nothing.

## 9b. LLD: Watchlist Alerts

The scheduled scan (`alerts-scan`) runs after the candle fetch. It reads stored candles and stored pattern events only.

```mermaid
flowchart TD
    W[("ops.watchlist<br/>source, segment, security, timeframe")] --> D["Refresh pattern events<br/>from stored candles"]
    D --> F{"Newest stored bar fresh?<br/>end at or after expected bar, now minus 15 min"}
    D --> P["Plan: raise, invalidate, withdraw"]
    P --> T["One transaction"]
    T --> A[("ops.alert<br/>open, invalidated, withdrawn")]
    F --> R["Freshness per watch<br/>exit 1 when stale, no data or error"]
    A --> S["alerts-show, local only"]
```

| Rule | Definition |
| --- | --- |
| Identity | (detector, pattern, direction, anchor start); the detector version is not part of it |
| Raise | Event confirmed within 24 hours before now (`LOOKBACK`) and not failed by now, with no alert row for its identity yet. An identity is raised at most once, so an invalidated or withdrawn one is never raised again |
| Invalidate | Open alert whose event has `invalidated_at` at or before now closes as invalidated at that time |
| Withdraw | Open alert whose identity is no longer among the stored events closes as withdrawn at now |
| Freshness | Newest stored bar of the watched timeframe must end no earlier than the bar the calendar expects by now minus 15 minutes (`GRACE`). When no session closed in the last 14 days the state is `no_session`, which is not a failure. Only the newest bar is checked; gaps in the history are reported by the fetch log |

Storage (migration 0018): `ops.watchlist` has one row per source, segment, security and timeframe. `ops.alert` has one row per raised alert, unique on identity, with a status (open, invalidated or withdrawn) and its status time. Check constraints keep confirmation after the anchor and keep status and status time consistent.

### As built in Phase 34

- `analysis/alerts.py` (pure) holds the rules above. `analysis/alert_scan.py` runs one scan per watch: the default pattern snapshot, freshness, the plan, then the writes in one transaction. It fetches nothing.
- CLI: `watchlist-add` (default timeframes `1d,60m,15m`), `watchlist-remove`, `watchlist-show`, `alerts-scan`, `alerts-show` (open by default; `--status invalidated`, `withdrawn` or `all`).
- Freshness is kept as the scan's exit code and output, not as rows.
- Per-watch errors (no current instrument, no calendar for the year, a segment the calendar lacks) are reported on the watch and the scan continues. Database errors stop the scan.
- Alerts are per source (`dhan` or `yfinance`). Delivery is local only; cloud delivery is deferred (2026-11-09).

## 10. LLD: API Surface (implemented core, extensions below)

The table remains the logical API surface; the implemented `/api/v1` routes are detailed in the Phase 35 section below.

| Area | Endpoint | Purpose |
| --- | --- | --- |
| Instruments | `GET /instruments`, `GET /instruments/{id}` | Search and resolve contracts |
| Candles | `GET /candles?instrument&interval&from&to` | Chart data, 1m to max |
| Patterns | `GET /patterns?instrument&interval&from&to` | Chart overlays |
| Options | `GET /chain?underlying&expiry&at`, `GET /options/shortlist` | Chain, OI and IV views |
| Context | `GET /news?instrument&focus&region&as_of`, `GET /sentiment`, `GET /participants`, `GET /cross-market` | Context panels, India and global news by request |
| Agents | `GET /discussions`, `GET /discussions/{id}` | Panel discussions |
| Analysis runs | `POST /runs` (instrument, as-of date, optional focus question), `GET /runs/{id}`, `GET /runs/{id}/report` | Batch TradingAgents runs |
| Scoreboard | `GET /scoreboard?pattern&instrument&interval` | Measured outcomes and sample sizes |
| Ops | `GET /health`, `GET /feed/status` | Freshness, gaps, token validity |
| Live | `WS /ws` with channels `candles`, `patterns`, `discussions`, `runs`, `alerts` | Push updates |

Every read endpoint accepts an `as_of` time, so the web app can replay a past moment with the same data the agents saw.

### As built in Phase 35 (slice 1)

- Layout: `api/` beside `cli/` (installed with the optional `api` extra; `tradingagents-api` or `python -m api`). `api/main.py` builds the app; `settings.py` reads the environment; `security.py` checks the key; `deps.py` gives each request one connection; `errors.py`, `middleware.py` and `log.py` give one error shape, request ids and JSON logs; `schemas/` holds the Pydantic models; `v1/` holds the routers.
- Shared logic: `tradingagents/services/` holds what used to sit inside CLI commands, and both the CLI and the API call it. `instruments.resolve` replaces the instrument lookup copied into eleven commands (indicators, levels and patterns compute and show, the scoreboard, `monitor-run`, `watchlist-add`, `watchlist-remove`, `candles-show`): the nearest future with `--future`, else the first index or stock match, indices before stocks and NSE before BSE. `candles.candle_view` is the `candles-show` logic, `levels.levels_view` the `levels-show` logic, and `watchlist.parse_timeframes` the watch timeframe rule. CLI output and exit codes are unchanged.
- Routes under `/api/v1`: `GET /instruments?symbol=`, `GET /instruments/{symbol}/candles|indicators|levels|patterns|pattern-scoreboard|setup-report`, `GET /pattern-detectors`, `GET|POST /watchlist`, `DELETE /watchlist/{symbol}`, `GET /alerts`, `POST /alert-scans`. `GET /health` and `GET /ready` are unversioned and need no key.
- Authentication: one key, `TRADINGAGENTS_API_KEY` of 32 or more characters, sent as a Bearer token and compared in constant time. The API will not start without it. The default bind is 127.0.0.1.
- Errors: `{"error": {"code", "message", "request_id", "details"?}}`. 404 for an unknown symbol; 422 for invalid input; 409 while another alert scan runs in the process; 503 when the database is unavailable, timed out (`TRADINGAGENTS_API_STATEMENT_TIMEOUT_MS`, 30 s by default) or not migrated. Responses never carry database text or stack traces; the scrubbed detail is logged under the same request id.
- Where the CLI exits 1 on empty stored data, the API returns 200 with an empty list. A stale watch is `all_ok: false` in the scan result, not an error. The setup report returns JSON and its Markdown and writes no file on the server.
- Times are returned in India time with the offset.
- Subsequent Phase 35 work added derivatives/context reads, analysis-run jobs, the live-feed WebSocket and provider/calculation persistence. Migrations through `0024` are in use.

### As built in the provider and web extensions (Phase 35/38)

F&O capture tries distinct active expiries nearest first. A failed expiry does not block later expiries. Sequential provider fallback stops on any nonempty chain or inserted, updated or unchanged futures candle. Empty and fully rejected batches alone do not count as coverage. Partial coverage does not trigger a second provider for missing symbols.

The dashboard shares simultaneous JSON GETs for the same URL unless an abort signal is supplied. Settled reads are not cached; successful POST and DELETE requests invalidate pending read sharing. Indicator readouts require an exact match to the displayed candle timestamp.

Process topology: every provider scheduler and the analysis worker is a leader-gated job. A job ticks only in the process whose session holds its Postgres advisory lock (`services/leader.py`); a crashed or disconnected holder releases it and another process takes over on its next poll. The API can run with `TRADINGAGENTS_SCHEDULERS=false` while `tradingagents ingest` runs the provider jobs. Worker start-up recovery runs on its thread after the lock is won, so an unreachable database no longer blocks API start-up and one process cannot fail runs another live process is executing. A database restart during a run can still mark that run interrupted in a multi-process deployment.

Requests borrow from a `psycopg_pool` pool of checked autocommit connections and answer 503 `database_unavailable` after 3 seconds without one. `persist_calculation` writes the calculation run and its snapshot in one transaction. `/api/v1/data-health/status` classifies stored intraday data as live (newest F&O capture within 5 minutes during the session), delayed, no_data, closed or unknown, and lists the latest attempt and success per provider and dataset.

The browser follows live events per kind with a one-second trailing throttle and re-reads over REST after a reconnect, because missed events are not replayed. Option chains, the F&O analysis and analysis runs raise no events, so their screens poll instead. Scoreboard hit rates carry a 95% Wilson interval.

- `tradingagents/dataflows/vendors/upstox.py` implements the normalized `MarketDataProvider` using Upstox read-only REST endpoints. It maps v3 historical arrays (`timestamp, OHLCV, OI`), v2 option-chain market data and Greeks, instrument search, quotes/OHLC and market analytics. Tokens come only from server environment variables.
- `services/fno_provider.py` selects `dhan` or `upstox` from `TRADINGAGENTS_FNO_PROVIDER`. `tracked_capture_cycle_with_fallback` runs the alternate only when the primary produces no chain or futures data; every attempt remains visible in `ops.provider_run`.
- Migration `0024_canonical_market_dedup.sql` changes the candle primary key to canonical instrument/time identity. Source priority defaults to `upstox > dhan > yfinance`, while `ops.provider_run` and fetch logs preserve provenance. Option-chain snapshots get a normalized content hash and are deduplicated within a five-minute window across providers.
- The React/Vite frontend reads through the FastAPI proxy. It does not calculate EMA, RSI, ATR, VWAP, levels or patterns; those values come from backend endpoints. The advanced chart supports candle/line modes, 25/75/150/all ranges, zoom and keyboard controls, magnet crosshair, volume, EMA 20/50/200, optional VWAP, support/resistance, pattern markers and hover OHLC/volume/RSI/ATR readouts.
- The chart is responsive by viewport and container size. Mobile uses a bottom-sheet indicator menu and a below-chart readout to avoid axis overlap. `npm run build`, `npm run lint` and `npm test` pass.

## 11. LLD: Deployment

```mermaid
flowchart LR
    subgraph CLOUD["Cloud VM, provider to be chosen"]
        subgraph COMPOSE["Docker Compose"]
            PG[("Postgres")]
            REC["recorder<br/>feed, candles, patterns"]
            CTX["context jobs<br/>reports, news, macro"]
            AGW["agent worker<br/>monitor, panel, batch runs"]
            APIS["api<br/>FastAPI"]
            WEBS["web<br/>static frontend"]
        end
        SECRETS["Secret store<br/>Dhan token, TOTP, LLM key"]
        BACKUP["Object storage<br/>nightly backups"]
    end
    USER["You, browser"] --> WEBS
    WEBS --> APIS
    APIS --> PG
    REC --> PG
    CTX --> PG
    AGW --> PG
    SECRETS --> REC
    SECRETS --> AGW
    PG --> BACKUP
    REC --> DHANX["Dhan APIs"]
    AGW --> LLMX["LLM provider"]
```

Local development uses the same Compose file with Postgres only, plus mocked HTTP and recorded samples. A calendar-aware scheduler starts the recorder before market open and stops it after close.

## 12. Technology Choices

| Concern | Choice | Status |
| --- | --- | --- |
| Language | Python 3.11+ (existing) | Decided |
| Database | Postgres, one schema per domain | Decided |
| Event bus | Postgres LISTEN/NOTIFY with small payloads; move to Redis Streams only if measured throughput needs it | Built for live API updates |
| API | FastAPI with REST and WebSocket | Built (Phase 35) |
| Frontend | React 19 + TypeScript + Vite, TradingView Lightweight Charts for charts | Built/in progress (Phase 38); attribution retained |
| Agents | Existing LangGraph and LLM client factory | Decided |
| Deployment | Docker Compose on one cloud VM first | Proposal |
| LLM provider | Project's existing LLM client factory; the monitor's experts and skeptic use the `quick` tier (default `openai`, `gpt-6-luna`, changeable in config) and the moderator uses the `deep` tier | Decided (Phase 32; moderator tier Phase 33) |

## 13. Phase Map

| Component | Phases |
| --- | --- |
| Dhan/Upstox access and instruments | 1-2 and the Upstox provider extension (implemented; Upstox live check pending) |
| Postgres, provider interface, canonical dedup, calendar, candles, timeframes | 3-7 plus migration 0024 |
| Existing TradingAgents on stored Indian data | 8 |
| Live feed, recorder, token refresh, cloud | 9-12 |
| Indicators, levels, patterns, futures | 13-17 |
| Options analytics and option-chart patterns | 18-22 |
| Weights, participants, India and global news, news scope, sentiment, Indian macro, cross-market | 23-27 |
| TradingAgents India analysts, tools and config | 28-29 |
| Scoreboard, reports, monitor agent, expert panel, alerts | 30-34 |
| API service, replay and A/B, paper tracking, web app | 35-38 |

## 14. Main Risks

| Risk | Mitigation |
| --- | --- |
| Dhan feed behaviour differs from its docs (tick-by-tick versus snapshot, stale first tick) | Measure in the first recording week; store both timestamps; filter by age |
| Data gaps from disconnects or a stopped VM | Gap table, freshness alerts, never silent fills |
| More reports confuse the agents instead of helping | A/B through `backtest` (36); keep reports short and evidence-based |
| Chart patterns have weak predictive power | Scoreboard with sample sizes decides trust |
| LLM cost | Event triage, cooldowns, capped rounds, daily budget |
| Indian sentiment and fundamentals coverage is thin in the existing vendors | Own news store and sentiment (25-26); fundamentals optional for indices and F&O |
| Data licensing if the product is ever sold | No redistribution of raw data; `source` on every row; confirm licences before any sale |
