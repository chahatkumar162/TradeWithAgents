# India F&O Platform: Architecture (HLD and LLD)

Last updated: 2026-10-29. Companion to [INDIA_FNO_ROADMAP.md](INDIA_FNO_ROADMAP.md); phase numbers below refer to that roadmap.

Status: phases 1-2 are built (Dhan connection check, instrument resolver). Everything else here is the agreed design, not yet implemented. Items marked **proposal** still need the user's confirmation.

## 1. Goals and Principles

The final product is a web app for one user (personal use first) that shows live and historical Indian market data, deterministic analysis, sentiment and agent discussions, for NSE, BSE and MCX spot, futures and options. It is analysis only: no order placement.

1. **One evidence layer.** All data lands in Postgres with `source`, exchange time and receive time. The CLI, the existing TradingAgents graph, the live agents and the web app all read the same evidence, so they cannot disagree on numbers.
2. **Code computes, LLMs explain.** Indicators, levels, patterns, OI and Greeks checks are deterministic code. Agents discuss structured evidence and cite it; they never read raw candles to "see" patterns.
3. **Point in time.** Every read takes an "as of" time, so batch runs, replay and backtests have no lookahead.
4. **Swappable provider.** Dhan is the first adapter behind a narrow provider interface.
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
| Storage | Postgres with one schema per domain | Idempotent upserts; daily partitions for ticks and chain snapshots; versioned migrations |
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

## 5. LLD: Package Layout (proposal)

```text
tradingagents/
  dataflows/vendors/
    dhan.py               # connection check (done)
    dhan_instruments.py   # instrument master (done)
    dhan_market.py        # candles, expiries, option chain fetch and parsing (4); stored in 6 and 18
    dhan_feed.py          # WebSocket client and binary decoder (9)
    postgres.py           # store-backed vendor for the router (8)
  market/
    models.py             # Instrument, Candle, Tick, OptionQuote, ChainSnapshot, Interval (4, done)
    provider.py           # MarketDataProvider protocol (4, done)
    calendar.py           # trading days, sessions; calendars/<year>.toml (5, done)
    aggregate.py          # timeframe aggregation, computed on read (7, done)
    validate.py           # candle checks against the calendar (6, done)
    backfill.py           # chunked, resumable candle backfill (6, done)
  store/
    db.py                 # connection pool, transactions (3)
    migrations/           # versioned SQL (3)
    repos/                # one repository per schema (3+)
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
    options.py            # shortlist, risk, OI and IV (19, 21-22)
    scoreboard.py         # (30)
  context/
    heavyweights.py participants.py news.py sentiment.py cross_market.py   # (23-27)
  agents/
    analysts/derivatives_analyst.py, pattern_analyst.py                     # (28)
    tools.py              # new evidence tools (28)
  live_agents/
    monitor.py panel.py runner.py                                           # (32-33)
api/
  main.py                 # FastAPI app (35)
  routers/                # instruments, candles, patterns, chain, news, agents, runs, ops
  ws.py                   # WebSocket hub fed by the bus
web/                      # frontend (38)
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
    MARKET_CHAIN_SNAPSHOT ||--o{ MARKET_OPTION_QUOTE : contains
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
    MARKET_OPTION_QUOTE {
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
        text source
        timestamptz published_ts
        timestamptz retrieved_ts
        text dedupe_key
        text region
        jsonb entities
        jsonb tags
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

Partitioning: `market.tick`, `market.chain_snapshot` and `market.option_quote` are range-partitioned by day. Candle primary key is `(instrument_id, interval, ts_start)`. Instrument rows keep `valid_from` and `valid_to` because Dhan security IDs and lot sizes change over time.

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

Default topic mapping (proposal, tuned in phase 26):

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

## 10. LLD: API Surface (proposal)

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
| Event bus | Postgres LISTEN/NOTIFY with small payloads (row ids); move to Redis Streams only if measured throughput needs it | Proposal |
| API | FastAPI with WebSocket | Proposal |
| Frontend | React with TypeScript, TradingView Lightweight Charts for candles (check its attribution terms) | Proposal |
| Agents | Existing LangGraph and LLM client factory | Decided |
| Deployment | Docker Compose on one cloud VM first | Proposal |
| LLM provider | Undecided | Open |

## 13. Phase Map

| Component | Phases |
| --- | --- |
| Dhan access and instruments | 1-2 (done) |
| Postgres, provider interface, calendar, candles, timeframes | 3-7 |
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

