# TradingAgents Codebase Architecture

Implementation-driven architecture reference for the checked-out repository.
This describes the Python package and CLI as implemented, not the future
platform proposals in `INDIA_FNO_ARCHITECTURE.md` or `INDIA_FNO_ROADMAP.md`.

**Version observed:** 0.7.0 (`tradingagents.__version__`).  
**Evidence convention:** each material statement is followed by repository
paths and implementation symbols. A symbol citation without line numbers is
intentional where the source view did not provide reliable line ranges.

## 1. Executive Summary

TradingAgents is a local Python CLI and importable framework that runs a
LangGraph-based, multi-agent analysis of a ticker and analysis date. It gathers
market, news, social, macro and company information through read-oriented
tools, generates analyst reports, runs bull/bear and risk debates, and returns
a five-tier rating plus a written transaction proposal. The toolchain does not
submit orders. A programmatic caller can use `TradingAgentsGraph`; the installed
console script enters through Typer's `cli.main:app`.

The principal path is: CLI selections and configuration -> two LLM tiers ->
parallel selected analysts and a memory-settlement step -> bull/bear research
loop -> research plan -> trader proposal -> three-agent risk loop -> portfolio
decision -> local logs, optional report files and a memory-log entry.
Checkpoints, the decision memory, report output, and a typed Dhan/Postgres
market-data subsystem are all present, but are distinct storage and execution
paths.

Architectural strengths include explicit graph construction and bounded loops,
date-aware data tools, typed decision schemas, selectable vendor chains,
run-scoped configuration, graph-shape-aware resume IDs, safe ticker path
components, and several secret-redaction/file-locking measures.

The most important limitations are that market and social sources remain
external and variably point-in-time; prompt text includes untrusted external
content; local logs, memory and checkpoint state are not encrypted; and the
Dhan/typed market provider and Postgres candle store are not the default
analyst graph path. A missing/unparseable final rating becomes `REVIEW`, not a
tradeable rating. This is research software, not an execution or portfolio
simulation service.

Evidence: `tradingagents/__init__.py :: __version__`; `pyproject.toml ::
[project.scripts]`; `cli/main.py :: analyze()`; `tradingagents/graph/setup.py ::
GraphSetup.setup_graph()`; `tradingagents/graph/trading_graph.py ::
TradingAgentsGraph.propagate()`; `tradingagents/agents/rating.py :: run_rating()`;
`tradingagents/backtest.py :: run_backtest()`.

## 2. Analysis Scope and Coverage

### 2.1 Repository scope

| Area | Coverage | Architectural result |
|---|---|---|
| `cli/` | Full file inventory; primary run, prompt/selection and command paths inspected | Typer commands, interactive/headless setup, stream display, reporting |
| `tradingagents/agents/` | Full module inventory; all registered agent factories and shared schemas/state inspected | Four selectable analysts, five debate/decision agents, tool and memory support |
| `tradingagents/graph/` | Primary graph, routing, propagation, analyst plan and checkpoint paths inspected | Parallel analyst subgraphs, two bounded discussion loops, SQLite resume |
| `tradingagents/dataflows/` and `vendors/` | Full vendor scope reviewed, including router and network/date/file helpers | Router-mediated APIs plus separately called social and Dhan paths |
| `tradingagents/llm_clients/` | Factory, provider registry, auth, representative native and compatible clients inspected | Two model tiers; multiple native and OpenAI-compatible providers |
| `tradingagents/memory/`, reporting, portfolio and backtest | Core persistence and result paths inspected | Markdown memory, JSON run state, optional report tree, grid evaluation |
| `tradingagents/market/`, `store/` | Models, calendar, aggregation, validation, backfill, DB/migrations and CLI integration inspected | Dhan/Yahoo provider contract and local Postgres candles, used by dedicated commands |
| `tests/` | 103 test files inventoried; selected test names cross-checked against the paths | Broad unit/regression suites; external-service tests are marked integration |
| Root docs/config/deployment | README, package metadata, environment examples, Docker files and existing India design docs inspected | Python package and CLI container; no web/API deployment or checked-in CI workflow found |

Excluded from code conclusions: `.venv/`, `build/`, `tradingagents.egg-info/`,
pytest/cache/bytecode output, and binary/large data artifacts except where an
importer or runtime path consumes them. The repository has local `.env` files;
their contents were not read or reproduced. The repository also contains large
Dhan scrip-master CSVs, but their presence does not establish automatic runtime
loading; the Dhan instrument loader and its command are the verified consumers.

Coverage is implementation-focused, not a claim that every line of every test,
vendor parser, generated artifact, or upstream SDK was audited. The vendor
review and the source inventory covered all first-party provider modules;
dynamic dispatch behavior is described from registration and caller evidence.
No live provider calls were made.

Evidence: `pyproject.toml :: [tool.pytest.ini_options]`; `cli/main.py ::
app`; `tradingagents/dataflows/router.py :: VENDOR_METHODS`;
`tradingagents/market/provider.py :: MarketDataProvider`;
`INDIA_FNO_ARCHITECTURE.md` (proposal/status document, not runtime authority).

## 3. Repository and Module Map

| Location | Purpose and important contents | Upstream / downstream and runtime relevance |
|---|---|---|
| `main.py` | Small programmatic example constructing `TradingAgentsGraph` and calling `propagate()` | Alternative source-tree launcher; not the installed console-script target |
| `cli/main.py`, `cli/run.py` | Typer app/commands; analysis configuration, graph streaming, progress, decision recording and report prompts | User entrypoint into graph, backtest and India-market commands |
| `cli/selections.py`, `cli/prompts.py`, `cli/models.py`, `cli/prefs.py` | Ticker/date/analyst/model/provider selection, API key prompt, preferences and enums | CLI input and provider setup; not required by the importable graph API |
| `cli/display.py`, `cli/stats_handler.py`, `cli/updates.py` | Rich live interface, callback accounting and update notices | Presentation/observability; does not determine graph decisions |
| `tradingagents/agents/` | Analyst factories, debate agents, decision managers, state, tools, context, schemas and rating parsing | Nodes registered by `GraphSetup`; `context.py` also resolves ticker identity |
| `tradingagents/graph/` | `TradingAgentsGraph`, `GraphSetup`, `ConditionalLogic`, `Propagator`, analyst plan and checkpoint helpers | Primary workflow orchestration and state lifecycle |
| `tradingagents/dataflows/` | Vendor router, run/global config, date windows, network helpers, file locks, errors and ticker normalization | Supplies graph tools and separate CLI market-provider paths |
| `tradingagents/dataflows/vendors/` | Yahoo, Alpha Vantage, SEC, FRED, Polymarket, Postgres, Dhan, Reddit and StockTwits adapters | Some are router-registered; others are direct/optional; see section 9 |
| `tradingagents/llm_clients/` | Tier factory, provider clients, provider/model catalog, capabilities, key mapping and ChatGPT sign-in | Constructs every model used by graph nodes; Bedrock is an optional dependency |
| `tradingagents/memory/` | Markdown decision log, outcome settlement and LLM reflection | Loaded by `Memory Log`; decisions are recorded at successful run completion |
| `tradingagents/market/` | Typed instruments, candles/ticks/options, Dhan/Yahoo provider contract, calendar, validator, aggregator and backfill | Dedicated India-market CLI functionality; not the default graph's tool path |
| `tradingagents/store/` | Postgres connection, migration, instrument/candle operations and SQL migrations | Used by Dhan instrument/candle CLI commands and optional Postgres data vendor |
| `tradingagents/reporting.py`, `report_html.py` | Sectioned Markdown and self-contained HTML reports | Used by CLI and `TradingAgentsGraph.save_reports()` |
| `tradingagents/backtest.py`, `portfolio.py` | Decision-quality date/ticker grid; caller-supplied holdings/cash parsing/rendering | Backtest uses the graph and an isolated memory log; it is not an order simulator |
| `tests/` | Unit and opt-in integration regression tests | Cross-checks CLI, graph, providers, point-in-time behavior, storage and output |
| `store/migrations/`, `market/calendars/` | SQL migrations and calendar TOML | Used by typed market/storage functions |
| Root packaging/deployment | `pyproject.toml`, `requirements.txt`, `.env.example`, Dockerfile and compose file | `tradingagents` console entrypoint; Docker runs the CLI as non-root |

**Not found in the checked-in runtime:** a web server, REST API, user/auth
authorization layer, background scheduler, live WebSocket ingestion service,
or CI workflow directory. Docker Compose includes the CLI, optional Ollama and
local Postgres, not a web/API tier.

Evidence: `pyproject.toml :: [project.scripts]`; `main.py :: ta`;
`cli/main.py :: app`; `tradingagents/market/provider.py ::
MarketDataProvider`; `docker-compose.yml`; `Dockerfile`.

## 4. Overall System HLD

```mermaid
flowchart LR
    User["�� User or Python caller"] --> Entry["��️ Typer CLI or TradingAgentsGraph"]
    Entry --> Config["⚙️ .env and DEFAULT_CONFIG"]
    Config --> Factory["�� Quick and deep LLM clients"]
    Entry --> Graph["��️ LangGraph orchestration"]
    Factory --> Graph
    Graph --> Analysts["�� Selected analyst subgraphs"]
    Graph --> Memory["�� Memory settlement and lesson lookup"]
    Analysts --> Debate["�� Bull and bear research"]
    Debate --> Trader["�� Trader proposal"]
    Trader --> Risk["⚖️ Aggressive, conservative, neutral"]
    Risk --> PM["��️ Portfolio Manager"]
    Analysts --> Tools["�� Agent tools"]
    Tools --> Router["�� Vendor router"]
    Router --> Yahoo["�� Yahoo Finance"]
    Router --> Alpha["�� Alpha Vantage"]
    Router --> SEC["�� SEC EDGAR"]
    Router --> FRED["�� FRED"]
    Router --> Poly["�� Polymarket"]
    Router --> PGVendor["�� Optional Postgres candles"]
    Analysts --> Social["�� Direct Reddit and StockTwits feeds"]
    Social --> Screen["�� Optional TypeSafe Jev screen"]
    Memory --> Yahoo
    Graph --> Checkpoint["�� Optional per-ticker SQLite checkpoint"]
    Graph --> StateLog["��️ Local JSON run-state log"]
    Graph --> MemoryFile["�� Local Markdown decision log"]
    PM --> Output["�� CLI display and optional Markdown / HTML reports"]
    subgraph MarketSubsystem["��️ Separate typed market-data subsystem"]
      Dhan["�� Dhan REST and instrument master"]
      YahooProvider["�� Yahoo typed candle provider"]
      Backfill["✅ Validate and backfill"]
      Postgres["�� Postgres ref / market / ops"]
      Aggregate["�� Stored-candle aggregation and display"]
      Dhan --> Backfill
      YahooProvider --> Backfill
      Backfill --> Postgres
      Postgres --> Aggregate
    end
```

The graph consumes language-model-written reports and proposals, not a live
portfolio ledger. The router is one data route; the sentiment agent fetches
some feeds directly, and the typed market subsystem has its own provider and
Postgres path. The default router is not wired to Dhan. Each provider's
credential and data coverage is conditional on configuration.

Evidence: `tradingagents/graph/setup.py :: GraphSetup.setup_graph()`;
`tradingagents/agents/tools.py`; `tradingagents/dataflows/router.py ::
VENDOR_METHODS`; `tradingagents/agents/analysts/sentiment_analyst.py ::
create_sentiment_analyst()`; `tradingagents/market/backfill.py :: backfill()`;
`cli/main.py :: candles_backfill()`.

## 5. Complete Execution Flow

```mermaid
sequenceDiagram
    actor User as �� User
    participant CLI as ��️ cli.main / cli.run
    participant Config as ⚙️ DEFAULT_CONFIG and run_config
    participant Graph as ��️ TradingAgentsGraph
    participant LLM as �� LLM providers
    participant Vendors as �� tools and data providers
    participant Store as �� local files / SQLite / Postgres
    User->>CLI: analyze ticker, date, analysts, provider options
    CLI->>Config: resolve env, preferences, flags and prompts
    CLI->>Graph: construct selected analyst graph
    Graph->>LLM: build quick and deep tier clients
    CLI->>Graph: create_run_state and stream_run
    par Selected analysts and memory node
      Graph->>LLM: analyst prompt / tool selection
      LLM->>Vendors: call selected read tool
      Vendors-->>LLM: formatted, date-clamped data
      LLM-->>Graph: analyst report
    and
      Graph->>Store: settle due decisions and read past lessons
      Store-->>Graph: past_context and memory_note
    end
    Graph->>LLM: bull / bear rounds
    Graph->>LLM: Research Manager plan
    Graph->>LLM: Trader proposal
    Graph->>LLM: risk debate rounds
    Graph->>LLM: Portfolio Manager rating and thesis
    Graph->>Store: JSON state and Markdown decision
    CLI->>Store: optional Markdown and HTML report tree
    CLI-->>User: final decision, rating or REVIEW, and optional files
```

1. Importing `tradingagents` loads `.env` found from the working directory,
   then `.env.enterprise` without replacing already-set variables. The default
   config is constructed from defaults and the `TRADINGAGENTS_*` override map.
2. The CLI callback starts analysis only when no subcommand is selected.
   `run_analysis()` validates unattended gaps before model use, resolves
   interactive selections, merges selected values into a run config, and
   constructs `TradingAgentsGraph`.
3. Construction binds the run config, creates result/cache directories, builds
   quick/deep LLM clients, memory/reflection support, routing logic and graph.
   `create_run_state()` resolves ticker identity best-effort and renders optional
   portfolio context; `Propagator` initializes the state.
4. The graph runs the selected analyst subgraphs and `Memory Log` from `START`.
   Analysts may call only their registered tools; tool arguments use injected
   ticker/date state where defined. Data tool date requests are clamped to
   `trade_date`.
5. After all first-step nodes finish, bull/bear researchers debate; the
   Research Manager forms a structured plan; the Trader proposes an action;
   three risk analysts debate; the Portfolio Manager synthesizes a final rating.
6. Successful graph execution records JSON state and a Markdown memory entry.
   The CLI optionally saves a report tree and HTML. Backtest runs the same
   graph for a grid with an isolated memory file, then settles outcomes.

Failure paths: invalid ticker/date/analyst/config is rejected at CLI/setup;
LLM/provider errors usually fail the graph unless the relevant helper has a
fallback; optional router categories can yield unavailable/no-data sentinels;
memory settlement/read failures are recorded in `memory_note` and do not
discard analyst work; backtest isolates failures per cell; checkpointed runs
retain a partial checkpoint after interruption and clear it after success.
No transaction or order-placement step exists.

Evidence: `tradingagents/__init__.py :: load_dotenv`; `tradingagents/default_config.py ::
build_default_config()`; `cli/run.py :: run_analysis()` and
`_build_run_config()`; `tradingagents/graph/trading_graph.py ::
TradingAgentsGraph.__init__()`, `create_run_state()`, `_memory_step()`,
`_run_graph()`; `tradingagents/graph/propagation.py ::
Propagator.create_initial_state()`; `tradingagents/backtest.py ::
run_backtest()`.

## 6. Component-Level Architecture

| Component | Purpose, interface and data | Callers / consumers | State, errors and security notes |
|---|---|---|---|
| CLI app | Typer `app`; commands include analysis, backtest, sign-in/out, Dhan check/resolve, DB migration/status/instrument load, calendar and candle backfill/show | User -> `cli.main`; `analyze()` -> `run_analysis()` | Parses and validates common inputs; command-specific errors become terminal messages/exits; local terminal is the trust boundary |
| Run coordinator | `TradingAgentsGraph`; `propagate()` returns `(final_state, rating)`; `stream_run()` emits message/state updates | CLI or Python caller | Owns config, graph, checkpoint scope, memory, final state and logs |
| Graph builder | `GraphSetup.setup_graph(selected_analysts, memory_node)` composes analyst subgraphs and decision nodes | Run coordinator | Rejects unknown/empty analyst selection through `build_analyst_execution_plan()` |
| Agent nodes | Factories return state-transforming functions; schema-backed managers produce typed decisions where provider supports them | Graph | Read reports/context/debate state; write named report/plan/decision fields; no execution orders |
| Analyst tools | LangChain `@tool` functions accept injected ticker/trade date and call `route_to_vendor()` | Analyst subgraphs' `ToolNode` | Read-only external/local data. Date tools clamp to run date; returned strings may contain untrusted provider content |
| Vendor router | Maps tool method -> vendor function, resolves explicit per-tool or category chain, classifies no-data/unavailable | `agents.tools` | Optional macro/prediction-market failures return sentinels; untyped vendor exceptions are logged and may continue fallback |
| LLM factory | `create_tier_client()` resolves provider, model, base URL and client kwargs | Graph constructor, Reflector | Key/env settings passed to provider SDK; SDK retries and timeouts vary by provider |
| Memory | Markdown append/update/read; settlement gets prices and asks a reflector LLM for a lesson | Graph `Memory Log`, backtest, later runs | File locks and atomic updates; plaintext; settlement failures remain pending |
| Checkpointer | LangGraph `SqliteSaver`, one DB per safe ticker, deterministic thread signature | Graph and CLI stream path | Stores graph state locally; checkpoint is cleared on successful completion |
| Report writers | Markdown section tree and standalone HTML page | CLI and graph helper | HTML output disables raw HTML/images and uses CSP; Markdown/JSON/log data remains local and unencrypted |
| Typed market provider/store | `MarketDataProvider`, calendar, validator, backfill and Postgres operations | `candles-backfill`, `candles-show`, DB commands | Separate from graph default; parameterized SQL for values, DB URL scrub/redact helper |
| Backtest | Repeats graph over ticker/date cells, summarizes settled rating/alpha outcomes | CLI `backtest` | Not a portfolio simulator; independent cells and same caller book if supplied |

Evidence: `cli/main.py :: app`; `cli/run.py :: run_analysis()`;
`tradingagents/graph/setup.py :: GraphSetup`; `tradingagents/agents/structured.py`;
`tradingagents/dataflows/router.py :: route_to_vendor()`;
`tradingagents/memory/log.py :: TradingMemoryLog`;
`tradingagents/graph/checkpointer.py :: get_checkpointer()`;
`tradingagents/report_html.py :: render_report()`;
`tradingagents/store/db.py :: connect()`.

### 6.1 Significant class relationships

```mermaid
classDiagram
    class TradingAgentsGraph {
        +config
        +quick_thinking_llm
        +deep_thinking_llm
        +memory_log
        +propagate()
        +stream_run()
        +create_run_state()
        +record_decision()
        +_memory_step()
    }
    class GraphSetup {
        +setup_graph()
    }
    class ConditionalLogic {
        +should_continue_debate()
        +should_continue_risk_analysis()
    }
    class Propagator {
        +create_initial_state()
        +get_graph_args()
    }
    class AgentState
    class TradingMemoryLog {
        +store_decision()
        +get_past_context()
        +update_with_outcome()
    }
    class Reflector {
        +reflect_on_final_decision()
    }
    class BaseLLMClient {
        +get_llm()
        +validate_model()
    }
    TradingAgentsGraph *-- GraphSetup
    TradingAgentsGraph *-- ConditionalLogic
    TradingAgentsGraph *-- Propagator
    TradingAgentsGraph *-- TradingMemoryLog
    TradingAgentsGraph *-- Reflector
    TradingAgentsGraph ..> BaseLLMClient : create_tier_client
    GraphSetup ..> ConditionalLogic : routes
    GraphSetup ..> AgentState : StateGraph schema
    Propagator ..> AgentState : builds initial
    BaseLLMClient <|-- OpenAIClient
    BaseLLMClient <|-- AnthropicClient
    BaseLLMClient <|-- GoogleClient
    BaseLLMClient <|-- AzureOpenAIClient
    BaseLLMClient <|-- BedrockClient
```

`TradingAgentsGraph` composes `GraphSetup`, `ConditionalLogic`, `Propagator`,
`TradingMemoryLog` and `Reflector`, and constructs tier clients through the
LLM factory. `GraphSetup` builds a `StateGraph` over `AgentState` and wires the
`ConditionalLogic` routers. Provider clients subclass `BaseLLMClient`; the
OpenAI-compatible registry is served by `OpenAIClient` subclasses. This diagram
shows composition/dependency relationships, not the per-node agent closures,
which are functions rather than classes.

Evidence: `tradingagents/graph/trading_graph.py :: TradingAgentsGraph.__init__()`;
`tradingagents/graph/setup.py :: GraphSetup`;
`tradingagents/graph/conditional_logic.py :: ConditionalLogic`;
`tradingagents/graph/propagation.py :: Propagator`;
`tradingagents/agents/state.py :: AgentState`;
`tradingagents/memory/log.py :: TradingMemoryLog`;
`tradingagents/memory/reflection.py :: Reflector`;
`tradingagents/llm_clients/base_client.py :: BaseLLMClient`;
`tradingagents/llm_clients/factory.py :: create_tier_client()`.

## 7. Agent Inventory and Agent-Level Design

Quick tier is used by analysts, researchers, risk debaters and Trader; deep
tier is used by Research Manager and Portfolio Manager. Prompt prose is an
objective, not a deterministic guarantee. Analysts are selected by key:
`market`, `social` (user-facing name sentiment), `news`, `fundamentals`.
Crypto selection removes fundamentals in the CLI.

| Exact graph node / factory | Objective and input | Tools / model | Output and next consumer |
|---|---|---|---|
| Market Analyst / `create_market_analyst` | Technical research; gets ticker, date and instrument context | `get_stock_data`, `get_indicators`, `get_verified_market_snapshot`; quick | `market_report`; Bull/Bear and Trader grounding |
| Sentiment Analyst / `create_sentiment_analyst` | Sentiment synthesis from pre-fetched headlines and social posts | Direct Yahoo news, StockTwits, Reddit; optional Jev screen; quick structured `SentimentReport` or free text | `sentiment_report`; Bull/Bear and risk agents |
| News Analyst / `create_news_analyst` | Company and macro/news context | `get_news`, `get_global_news`, `get_macro_indicators`, `get_prediction_markets`; quick | `news_report`; Bull/Bear and risk agents |
| Fundamentals Analyst / `create_fundamentals_analyst` | Company statements/profile/insider view | Fundamentals, balance sheet, cashflow, income statement, insider tools; quick | `fundamentals_report`; Bull/Bear and risk agents |
| Bull Researcher / `create_bull_researcher` | Builds and updates the positive investment thesis and responds to bear case | No tools; quick | `investment_debate_state` history/current response/count; Bear or manager |
| Bear Researcher / `create_bear_researcher` | Builds and updates the downside case and responds to bull case | No tools; quick | Same debate-state fields; Bull or manager |
| Research Manager / `create_research_manager` | Weighs debate and emits rating, rationale and strategic actions | No tools; deep structured `ResearchPlan`, free-text fallback | `investment_plan`; Trader |
| Trader / `create_trader` | Translates plan into Buy/Hold/Sell, reasoning and optional price/stop/sizing | No tools; quick structured `TraderProposal`, free-text fallback | `trader_investment_plan`; risk debate |
| Aggressive Analyst / `create_aggressive_debator` | Argues upside and challenges conservative/neutral views | No tools; quick | Risk debate fields; Conservative |
| Conservative Analyst / `create_conservative_debator` | Emphasizes downside and protection | No tools; quick | Risk debate fields; Neutral |
| Neutral Analyst / `create_neutral_debator` | Challenges both extremes and evaluates balance | No tools; quick | Risk debate fields; Aggressive or PM |
| Portfolio Manager / `create_portfolio_manager` | Weighs risk debate; final rating and thesis, may include target/horizon | No tools; deep structured `PortfolioDecision`, fallback rating parser | `final_trade_decision`, `final_rating`; END/report/memory |
| Memory Log node / `TradingAgentsGraph._memory_step` | Settles due prior decisions, retrieves lessons as of trade date | Yahoo closing prices and quick-tier `Reflector` during settlement | `past_context`, `memory_note`; only PM consumes lessons |

The analyst graph binds its `ToolNode` only to that analyst's `TOOLS` tuple.
Bull/bear and risk agents see prior reports and debate state, but their
factories do not register external tools. Manager/trader structured prompts
explicitly prohibit external tools; if structured output fails, the helper
tries plain text.

**Agent-to-state map:** analysts read `messages`, ticker, trade date,
`instrument_context`, `asset_type`; each writes its own report field.
Researchers read all reports and `investment_debate_state`, writing that
debate state. Research Manager reads debate history and writes `investment_plan`
and the debate's final response. Trader reads investment plan, optional market
report and portfolio context; writes `trader_investment_plan` and a message.
Risk nodes read reports, Trader plan, portfolio context and risk state; write
risk state. PM reads risk state, plans, `past_context`, portfolio context and
writes final decision/rating. Memory node reads ticker/date and returns memory
fields.

Evidence: `tradingagents/graph/setup.py :: analyst_factories` and node
registration; `tradingagents/graph/analyst_execution.py ::
ANALYST_NODE_SPECS`; each listed factory in
`tradingagents/agents/analysts/`, `researchers/`, `risk_mgmt/`, `managers/`
and `trader/trader.py`; `tradingagents/agents/tools.py`;
`tradingagents/agents/state.py :: AgentState`.

### Agent-to-tool matrix

| Agent | Tools offered | Additional direct fetch |
|---|---|---|
| Market Analyst | stock data, indicators, verified snapshot | None |
| Sentiment Analyst | None | Yahoo news, StockTwits, Reddit; optional Jev per-post screening |
| News Analyst | ticker/global news, macro indicator, prediction markets | None |
| Fundamentals Analyst | fundamentals, balance sheet, cashflow, income statement, insider transactions | None |
| Research, Trader, risk and portfolio managers | None | None |
| Memory Log helper | Not a graph tool | Settlement calls Yahoo close data; Reflector calls quick LLM |

### Agent communication diagram

This diagram shows information handoff (which agent's output another agent
reads), not LangGraph control edges. Control edges are in section 8.

```mermaid
flowchart TD
    Market["�� Market Analyst"] --> Reports["��️ Four report fields"]
    Sentiment["�� Sentiment Analyst"] --> Reports
    News["�� News Analyst"] --> Reports
    Fundamentals["�� Fundamentals Analyst"] --> Reports
    Reports --> Bull["�� Bull Researcher"]
    Reports --> Bear["�� Bear Researcher"]
    Bull <--> Bear
    Bull --> Debate["�� investment_debate_state"]
    Bear --> Debate
    Debate --> RM["��‍⚖️ Research Manager"]
    RM --> Plan["�� investment_plan"]
    Plan --> Trader["�� Trader"]
    Market --> Trader
    Trader --> Proposal["�� trader_investment_plan"]
    Reports --> Risk["⚖️ Aggressive / Conservative / Neutral"]
    Proposal --> Risk
    Risk --> RiskState["⚖️ risk_debate_state"]
    RiskState --> PM["��️ Portfolio Manager"]
    Plan --> PM
    Proposal --> PM
    Memory["�� Memory Log"] --> Past["�� past_context"]
    Past --> PM
    Portfolio["�� portfolio_context input"] --> Trader
    Portfolio --> Risk
    Portfolio --> PM
    PM --> Final["✅ final_trade_decision + final_rating"]
```

Evidence: report reads in `agents/researchers/bull_researcher.py`,
`bear_researcher.py`, `agents/risk_mgmt/*.py`; plan/proposal handoff in
`agents/managers/research_manager.py`, `agents/trader/trader.py`; `past_context`
to PM only in `agents/managers/portfolio_manager.py`; Trader market grounding in
`agents/trader/trader.py`.

### Agent responsibility matrix

| Agent | Category | Primary responsibility | Key reads | Key writes |
|---|---|---|---|---|
| Market Analyst | Analyst | Technical commentary and verified levels | messages, ticker/date/context | `market_report` |
| Sentiment Analyst | Analyst | Sentiment read from pre-fetched feeds | ticker/date/context | `sentiment_report` |
| News Analyst | Analyst | Company/macro news and forward context | ticker/date/context | `news_report` |
| Fundamentals Analyst | Analyst | Company statements, profile, insiders | ticker/date/context | `fundamentals_report` |
| Bull Researcher | Research/debate | Positive thesis and bear rebuttal | four reports, debate state | `investment_debate_state` |
| Bear Researcher | Research/debate | Downside thesis and bull rebuttal | four reports, debate state | `investment_debate_state` |
| Research Manager | Management/judge | Weigh debate into a directional plan | debate history, context | `investment_plan`, debate current response |
| Trader | Decision | Convert plan to action and levels | plan, `market_report`, portfolio | `trader_investment_plan`, messages |
| Aggressive Analyst | Risk | Argue upside/high-reward position | reports, proposal, portfolio, risk state | `risk_debate_state` |
| Conservative Analyst | Risk | Argue capital protection | reports, proposal, portfolio, risk state | `risk_debate_state` |
| Neutral Analyst | Risk | Argue balanced position | reports, proposal, portfolio, risk state | `risk_debate_state` |
| Portfolio Manager | Management/judge | Final rating and thesis | risk state, plans, `past_context`, portfolio | `final_trade_decision`, `final_rating` |
| Memory Log | Memory support | Settle past decisions and load lessons | ticker, trade date | `past_context`, `memory_note` |

### Agent-to-state-field matrix

R = reads, W = writes. Context = `company_of_interest` / `trade_date` /
`instrument_context` / `asset_type`. Reports = the four `*_report` fields.

| Agent | messages | Context | Reports | investment_debate_state | investment_plan | trader_investment_plan | risk_debate_state | past_context | portfolio_context | final_trade_decision / final_rating | memory_note |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Market Analyst | R/W | R | W(market) | | | | | | | | |
| Sentiment Analyst | R/W | R | W(sentiment) | | | | | | | | |
| News Analyst | R/W | R | W(news) | | | | | | | | |
| Fundamentals Analyst | R/W | R | W(fundamentals) | | | | | | | | |
| Bull Researcher | | R | R | R/W | | | | | | | |
| Bear Researcher | | R | R | R/W | | | | | | | |
| Research Manager | | R | | R/W | W | | | | | | |
| Trader | W | R | R(market) | | R | W | | | R | | |
| Aggressive Analyst | | R | R | | | R | R/W | | R | | |
| Conservative Analyst | | R | R | | | R | R/W | | R | | |
| Neutral Analyst | | R | R | | | R | R/W | | R | | |
| Portfolio Manager | | R | | | R | R | R/W | R | R | W | |
| Memory Log | | R(ticker/date) | | | | | | W | | | W |

Evidence: `tradingagents/agents/state.py :: AgentState`; each agent factory's
`return {...}` mapping and `state[...]` reads in the files cited above;
`tradingagents/graph/trading_graph.py :: _memory_step()` for the memory fields;
Trader market grounding and portfolio read in `agents/trader/trader.py`.

## 8. Graph and Workflow Design

```mermaid
flowchart TD
    Start((�� START)) --> Market["�� Selected analyst nodes"]
    Start --> Memory["�� Memory Log"]
    Market --> Barrier["�� All selected first-step nodes complete"]
    Memory --> Barrier
    Barrier --> Bull["�� Bull Researcher"]
    Bull --> DebateRouter{"�� Rounds reached?"}
    DebateRouter -->|No, next Bear| Bear["�� Bear Researcher"]
    DebateRouter -->|No, next Bull| Bull
    DebateRouter -->|Yes| Manager["��‍⚖️ Research Manager"]
    Bear --> DebateRouter
    Manager --> Trader["�� Trader"]
    Trader --> Aggressive["�� Aggressive Analyst"]
    Aggressive --> RiskRouter{"�� Risk turns reached?"}
    RiskRouter -->|No| Conservative["��️ Conservative Analyst"]
    Conservative --> RiskRouter
    RiskRouter -->|No| Neutral["⚖️ Neutral Analyst"]
    Neutral --> RiskRouter
    RiskRouter -->|Yes| Portfolio["��️ Portfolio Manager"]
    Portfolio --> GraphDone((�� END))
```

```mermaid
stateDiagram-v2
    [*] --> Initialize
    Initialize --> ParallelFirstSteps
    ParallelFirstSteps --> ResearchDebate: all selected analysts and memory node finish
    ResearchDebate --> ResearchDebate: bull/bear turn and round limit not reached
    ResearchDebate --> ResearchPlan: max debate turns reached
    ResearchPlan --> TraderProposal
    TraderProposal --> RiskDebate
    RiskDebate --> RiskDebate: risk speaker advances and limit not reached
    RiskDebate --> FinalDecision: max risk turns reached
    FinalDecision --> Persist
    Persist --> [*]
```

### 8.1 Node and edge catalogue

| Registration | Edge behavior |
|---|---|
| `START -> each selected analyst` | One analyst subgraph per selected spec; default selected set is market/social/news/fundamentals |
| `START -> Memory Log` | The runtime passes `_memory_step`; it runs beside analysts |
| `all first_steps -> Bull Researcher` | LangGraph waits for all parallel first-step nodes before beginning research debate |
| `Bull Researcher` and `Bear Researcher -> conditional router` | `should_continue_debate()` switches speaker by current response prefix, or routes to Research Manager after `2 * max_debate_rounds` turns |
| `Research Manager -> Trader -> Aggressive Analyst` | Direct edges |
| Each risk analyst -> conditional router | Speaker sequence Aggressive -> Conservative -> Neutral; after `3 * max_risk_discuss_rounds`, route Portfolio Manager |
| `Portfolio Manager -> END` | Final node |
| Analyst subgraph `START -> agent` | For no-tool spec, agent -> END |
| Tool-using analyst `agent -> tools or END` | Tool calls go to `ToolNode`; no calls ends with report |
| Analyst `tools -> agent or wrap_up -> END` | Tool rounds counted; at limit prompt to wrap up and finish |

The analyst subgraph returns only its report key to the parent state; its
message/tool history remains local to that analyst subgraph. `AgentState`
inherits `MessagesState`, whose message reducer handles message updates. Debate
state is returned as a replacement mapping by each node. A `DEBATE_PATH_MAP`
and `RISK_ANALYSIS_PATH_MAP` are supplied for every shared conditional edge so
router outputs always have registered targets.

### 8.2 Router and termination table

| Router | Condition | Return |
|---|---|---|
| `_tools_or_done` | Last message has tool calls | `"tools"`; otherwise `END` |
| `more_or_wrap_up` | Below `max_tool_rounds` and no three consecutive identical successful tool batches | `"agent"`; otherwise `"wrap_up"` |
| `should_continue_debate` | Count >= `2 * max_debate_rounds` | `"Research Manager"` |
| `should_continue_debate` | Current response starts with `"Bull"` | `"Bear Researcher"` |
| `should_continue_debate` | Otherwise | `"Bull Researcher"` |
| `should_continue_risk_analysis` | Count >= `3 * max_risk_discuss_rounds` | `"Portfolio Manager"` |
| `should_continue_risk_analysis` | Latest speaker Aggressive | `"Conservative Analyst"` |
| `should_continue_risk_analysis` | Latest speaker Conservative | `"Neutral Analyst"` |
| `should_continue_risk_analysis` | Otherwise | `"Aggressive Analyst"` |

Defaults are one bull/bear round and one risk round (two research turns and
three risk turns); CLI depth selection changes both counts unless a corresponding
environment override is set. Default per-analyst tool rounds are 20 and graph
recursion limit is 100; construction rejects a tool-round budget that cannot fit
under its recursion limit. LLM SDK retry budget is separately configurable.
Checkpoints use safe ticker filenames and a signature over run settings,
selected analysts, depth, asset type and portfolio fingerprint. There is no
application-level graph retry around arbitrary node failures.

Evidence: `tradingagents/graph/setup.py :: GraphSetup.setup_graph()`,
`_analyst_graph()`, `_tools_or_done()`; `tradingagents/graph/conditional_logic.py`;
`tradingagents/graph/analyst_execution.py :: build_analyst_execution_plan()`;
`tradingagents/graph/trading_graph.py :: _run_signature()`,
`begin_checkpoint()`; `tradingagents/graph/checkpointer.py`;
`tradingagents/default_config.py :: build_default_config()`.

## 9. Dataflow Design

```mermaid
flowchart LR
    Agent["�� Agent or sentiment node"] --> Tool["�� Tool wrapper or direct fetch"]
    Tool --> DateGuard["�� Clamp / filter to trade date"]
    DateGuard --> Router["�� route_to_vendor"]
    Router --> Provider["�� Configured vendor chain"]
    Provider --> Parse["�� Provider parse and normalize to report text"]
    Parse --> Agent
    Agent --> State["��️ AgentState report field"]
    State --> Debate["�� Research and risk synthesis"]
    Debate --> Decision["✅ Final rating and proposal"]
    subgraph MarketStore["��️ Separate typed candle path"]
      Dhan["�� Dhan or Yahoo MarketDataProvider"] --> Validate["�� Validate against calendar"]
      Validate --> Upsert["�� Postgres market.candle and ops.candle_fetch"]
      Upsert --> Read["�� candles-show / optional Postgres data vendor"]
    end
```

### 9.1 Router-backed source catalogue

| Tool/data family | Providers / invocation | Credentials and transformation | Cache/error/date behavior |
|---|---|---|---|
| Stock OHLCV and verified snapshot | Yahoo Finance, Alpha Vantage, Postgres; snapshot also has Yahoo fallback | API-specific results formatted as strings; Postgres reads daily candles and can fill configured source gaps | Vendor chain config; `NoMarketDataError`, unavailable/configuration sentinels; dated tools clamp to run date |
| Technical indicators | Yahoo, Alpha Vantage, Postgres | Indicator string normalized; tools split comma-separated requests; output formatted for LLM | Category/tool chain; date clamp in tool; provider-specific cache/rate limits |
| Fundamentals and statements | SEC EDGAR, Yahoo, Alpha Vantage | SEC filing facts filtered by filing/publication date; vendor-specific statement/profile formatting | Historical current profiles withheld; undated statements withheld; SEC point-in-time route for US filers |
| Company/news and insider data | Yahoo and Alpha Vantage | News items extracted/filtered/formatted; insider reports converted to text | Historical news coverage may be incomplete; undisclosed trades withheld in historical runs where filing date unavailable |
| Macro indicators | FRED | Alias -> series ID; observations formatted as requested window | Optional router category; requires `FRED_API_KEY`; historical cutoff |
| Prediction markets | Polymarket public endpoints | JSON-encoded market values parsed; forward/open markets filtered and ranked | Optional router category; as-of filter; no API key indicated |
| Sentiment-only direct data | Yahoo news, StockTwits, Reddit RSS | Posts/headlines are window-filtered and embedded in system prompt; optional Jev returns keep flags and stance summary | Not router-registered; social feeds are current/recent rather than a historical archive; failure may fall back unscreened |
| Typed market candles | `DhanProvider` or `YahooProvider` implement `MarketDataProvider` | Typed UTC `Candle`/`Instrument`; validator rejects malformed, duplicate, incomplete or off-session data; aggregation forms longer intervals | `candles-backfill` chunks, resumes after latest stored candle unless `--full`, logs fetch quality and upserts Postgres |

Default router categories select Yahoo for price/indicators/news, SEC then Yahoo
for fundamentals, FRED for macro and Polymarket for prediction markets; tool
overrides take precedence. An explicitly configured comma-separated list is the
chain; `"default"` selects all registered vendors for the method. Unavailable
vendors are skipped, no-data can fall through, and unavailable/throttled status
can take precedence over a later empty-data result. Optional categories return
sentinels; core-category failures may be raised. Router logging includes
provider exception text, so vendor-side secret sanitization is important.

### 9.2 Implemented but unconnected or conditional providers

- Dhan's `check_connection`, instrument master resolver and `DhanProvider`
  support authenticated status, contract lookup, historical candles and option
  chain methods. Dhan is **not** registered in the graph's `VENDOR_METHODS`;
  current CLI data commands call it directly.
- Reddit and StockTwits are direct sentiment-agent sources, not router vendor
  mappings. Jev screening only runs with `TYPESAFE_API_KEY`; request failures
  keep posts unscreened with a warning.
- `YahooProvider` also exposes typed instruments/expiries/options/candles; this
  is separate from the Yahoo router's legacy string/report functions.
- Postgres vendor reads the typed candle store only if selected; it is not the
  default data vendor.
- Historical company-profile/period statements/insider APIs without usable
  vintage information are withheld; SEC EDGAR filters statements by filing
  date. Reddit/StockTwits and current public news are not generally archived
  for repeatable backtests.

Evidence: `tradingagents/dataflows/router.py :: VENDOR_METHODS`,
`route_to_vendor()`; `tradingagents/agents/tools.py`; `tradingagents/dataflows/date_window.py`;
`tradingagents/dataflows/vendors/sec_edgar.py :: _statement()`;
`tradingagents/agents/analysts/sentiment_analyst.py :: create_sentiment_analyst()`;
`tradingagents/agents/post_screen.py :: jev_screen()`; `tradingagents/market/provider.py`;
`tradingagents/market/backfill.py :: backfill()`; `cli/main.py ::
candles_backfill()`.

## 10. State, Memory, and Persistence Architecture

The analyst loop compares ordered tool names, arguments and returned content within one private history. Call IDs link responses to requests but are not part of the comparison. Failed or empty tool messages do not trigger early completion. The final turn runs without tools.

Memory retrieval applies the resolution-date cutoff before selecting unique formatted lessons, newest first. Same-ticker decisions contribute up to 1,500 characters and reflections up to 800, plus truncation markers. The stored decisions are unchanged.

The India expert panel forwards up to 6,000 characters of complete lines per tool and 2,000 characters per peer reply, plus omission markers. Fully omitted tool output cannot establish quorum. The transcript retains complete replies. These are character limits, not guaranteed token or cost limits.

### 10.1 State schema and ownership

| Type/fields | Initial value / writer | Readers and lifecycle |
|---|---|---|
| `AgentState.messages` | Initial human message with ticker; `MessagesState` reducer merges messages | Analyst subgraphs and streamed CLI display |
| `company_of_interest`, `asset_type`, `instrument_context`, `trade_date` | Initialized from CLI/API; identity resolved at run start | All relevant agents/tools; date guards |
| `market_report`, `sentiment_report`, `news_report`, `fundamentals_report` | Empty strings; one matching analyst writes each | Bull/bear, Trader (market), risk team and output |
| `investment_debate_state`: `bull_history`, `bear_history`, `history`, `current_response`, `count` | Empty histories/response, count 0; bull/bear replace map and increment count | Debate router, researchers and Research Manager |
| `investment_plan` | Research Manager | Trader and Portfolio Manager |
| `trader_investment_plan` | Trader | Risk analysts and Portfolio Manager |
| `risk_debate_state`: three histories, `history`, `latest_speaker`, three current responses, `count` | Empty histories/strings, count 0; risk agents replace map and increment count | Risk router and Portfolio Manager |
| `final_trade_decision`, `final_rating` | Portfolio Manager; rating parser fallback may return `REVIEW` | CLI, report, state log, memory |
| `past_context`, `memory_note` | Memory Log node, initially empty | PM reads context; report header displays memory note |
| `portfolio_context` | Rendered from optional validated caller JSON; empty when absent | Trader, risk and PM |

The graph state is in-memory during the run, with optional checkpoint
serialization to a per-ticker SQLite DB. Separate outputs are a JSON state
snapshot under results, Markdown memory log, transient/live CLI display and
optional Markdown/HTML report tree. The typed market subsystem has Postgres
tables for instrument validity periods, source-specific candles and fetch
quality logs. No single persistence backend owns all state.

### 10.2 Memory and backtest lifecycle

`TradingMemoryLog.store_decision()` appends one pending tagged decision and
guards duplicate ticker/date entries. At the next run, `Memory Log` settles
eligible decisions by fetching closes after the analysis date, computing raw
and benchmark-relative returns over configured trading days, asking the quick
LLM for a reflection, and atomically replacing the pending entry with outcome
and reflection. `get_past_context()` injects recent same-ticker decisions and
cross-ticker lessons; historical runs include only lessons with a resolution
date no later than their `as_of`. The memory log is Markdown, file-locked and
atomic on update; it is plaintext. Backtest directs its own runs to an isolated
memory log, so results do not pollute the live context.

**State ownership:** Graph owns transient state; LangGraph checkpoint owns
resumable snapshots when enabled; `TradingMemoryLog` owns decision/outcome
history; JSON run log owns a completed-state snapshot; report tree owns
human-readable outputs; Postgres owns instrument/candle records only in the
typed market subsystem. Concurrent memory writes/settlement are guarded by
file locks; provider cache writes use locks and atomic replacement. No
application-level encryption, retention policy or multi-user tenant isolation
is implemented.

Evidence: `tradingagents/agents/state.py`; `tradingagents/graph/propagation.py ::
Propagator.create_initial_state()`; `tradingagents/memory/log.py ::
TradingMemoryLog.store_decision()`, `get_past_context()`,
`update_with_outcome()`; `tradingagents/memory/settlement.py ::
settle_pending()`; `tradingagents/graph/trading_graph.py :: _log_state()`;
`tradingagents/store/migrations/0002_ref_instrument.sql`,
`0003_market_candle.sql`.

## 11. Configuration and Dependency Architecture

### 11.1 Precedence and defaults

1. `tradingagents` import loads working-directory `.env` without overriding
   process environment, then `.env.enterprise` with `override=False`.
2. `build_default_config()` starts from built-in defaults and applies
   non-empty `TRADINGAGENTS_*` variables, coercing based on the default's type;
   malformed values raise instead of silently falling back. Directory
   environment variables are read directly while building defaults.
3. CLI saved preferences are defaults for prompts. Environment-set provider,
   model and language choices can skip prompts. Selected CLI provider/model
   values are placed in the run config. Explicit CLI checkpoint flag wins;
   absent flag preserves environment/default value. Explicit debate/risk
   environment values take precedence over research-depth selection.
4. Programmatic graph config is supplied at construction; `dataflows.config`
   merges nested dict settings one level and provides deep-copied `ContextVar`
   run configuration so concurrent graphs can use different vendors.

### 11.2 Important config and environment inventory

| Setting group | Keys / variables | Default behavior |
|---|---|---|
| LLM selection | `TRADINGAGENTS_LLM_PROVIDER`, `TRADINGAGENTS_*_THINK_LLM`, `*_THINK_PROVIDER`, tier and common backend URLs | OpenAI provider; separate quick/deep model fields; tier-specific provider can override |
| LLM knobs | temperature, retry budget, max tokens, OpenAI reasoning effort, Google thinking level, Anthropic effort | unset generally preserves SDK/provider defaults; default model tier values are in `default_config.py` |
| Graph | max debate rounds, max risk rounds, max tool rounds, checkpoint enabled | one debate cycle per team; 20 tool rounds; checkpoint off; recursion limit 100 |
| Output | language, results/cache/memory paths, benchmark ticker/map, holding period | English; `~/.tradingagents` subdirectories; region map and 5 trading-day outcome window |
| Data vendors | price/indicator vendor overrides, nested `data_vendors`, `tool_vendors`, candle sources | Yahoo prices/indicators/news; SEC+Yahoo fundamentals; FRED/Polymarket optional categories |
| Provider credentials | OpenAI/Anthropic/Google/Azure, xAI, DeepSeek, DashScope, Zhipu, MiniMax, OpenRouter, Mistral, Moonshot, Groq, NVIDIA, FRED, Alpha Vantage, SEC contact, Dhan, Postgres, TypeSafe, Bedrock | Provider-specific env names documented in `.env.example`; some providers use local/ambient auth |
| Local/optional service | `OLLAMA_BASE_URL`, `DATABASE_URL`, `AWS_REGION`/`AWS_DEFAULT_REGION`, `AWS_PROFILE`, `AWS_BEARER_TOKEN_BEDROCK`, Azure endpoint/deployment vars | Ollama local endpoint; Postgres only for typed market commands/vendor; Bedrock extra optional |

Provider selection supports native Anthropic/Google/Azure/Bedrock clients and an
OpenAI-compatible registry including OpenAI, ChatGPT, xAI, DeepSeek, Qwen
regions, GLM regions, MiniMax regions, OpenRouter, Mistral, Kimi, Groq, NVIDIA,
Ollama and generic compatible endpoints. Tier clients choose their own
endpoint/provider settings; SDK instances receive cross-provider token/retry
settings where supported.

### 11.3 Dependencies

`pyproject.toml` is authoritative: Python >=3.11; runtime dependencies include
LangChain/LangGraph, OpenAI/Anthropic/Google adapters, pandas, yfinance,
psycopg, requests, Typer/Rich/questionary, python-dotenv, cryptography and
support libraries. `langchain-aws` is the optional `bedrock` extra; Ruff,
pytest and pytest-subtests are dev extras. `requirements.txt` contains `.`
and delegates dependency declarations to the package manifest. No lock file is
present in the inventory. No runtime package-dependency usage audit or full
transitive supply-chain review was performed.

Evidence: `tradingagents/__init__.py`; `tradingagents/default_config.py ::
_ENV_OVERRIDES`, `build_default_config()`; `cli/run.py :: _build_run_config()`;
`tradingagents/dataflows/config.py :: run_config()`; `tradingagents/llm_clients/factory.py`;
`tradingagents/llm_clients/openai_client.py :: OPENAI_COMPATIBLE_PROVIDERS`;
`pyproject.toml`; `.env.example`; `requirements.txt`.

## 12. CLI and Interface Design

The installed entry point is `tradingagents = cli.main:app`. Bare invocation
runs `analyze`; commands are:

| Command | Inputs / purpose | Validation/output |
|---|---|---|
| `tradingagents [analyze options]` | Ticker, date, analyst set, portfolio JSON, checkpoint, report save/show/HTML | Interactive selections unless flags/env/preferences fill them; streams progress; report prompts after run |
| `backtest` | Comma-separated tickers, required date range, cadence, analyst set, asset type, optional portfolio/run ID | Validates grid/asset/analysts/tickers, reports failures and settlement status |
| `login chatgpt`, `logout chatgpt` | ChatGPT plan OAuth | Local loopback login; revoke or forget token |
| `dhan-check` | Read-only Dhan API entitlement/connection status | Escaped terminal output; nonzero exit if plan inactive/vendor failure |
| `dhan-resolve` | Underlying, optional CSV/date | Prints index/future/options info; no token needed |
| `db-migrate`, `db-status`, `db-load-instruments` | Postgres schema and dated Dhan instrument load | Uses `DATABASE_URL`; redacts/scrubs database errors and URLs |
| `market-calendar` | Optional date and segment | Prints sessions in IST; unknown calendar/segment exits |
| `candles-backfill` | Symbol, interval, date range, provider (`dhan` or `yfinance`), segment/future/full | Validates interval/range and DB state; validates/backfills and reports counts |
| `candles-show` | Symbol, interval/range/provider, base, partial and limit | Reads candles and optionally aggregates longer bars for display |

Ticker syntax is restricted to ASCII alphanumerics plus `._-^=` and 32
characters; analysis date must be canonical `YYYY-MM-DD` and not future.
Portfolio JSON is Pydantic-validated (`Position`, `PortfolioContext`) before
analysis. Backtest validates dates, interval and chosen analysts. Headless
analysis exits before calling models if required questions remain unanswered.
Terminal output uses Rich escaping for user/provider strings at many command
boundaries; error behavior is command-specific rather than a single global
exception handler.

Evidence: `pyproject.toml :: [project.scripts]`; `cli/main.py :: analyze()`,
`backtest()`, `dhan_check()`, `dhan_resolve()`, `candles_backfill()`,
`candles_show()`; `cli/prompts.py :: parse_ticker()`,
`parse_analysis_date()`, `parse_analysts()`; `cli/selections.py ::
unattended_gaps()`; `tradingagents/portfolio.py :: load_portfolio()`.

## 13. Functional Low-Level Design

### 13.1 Initialization, CLI and state

```mermaid
flowchart TD
    Import["Import tradingagents"] --> Env["Load .env then enterprise env"]
    Env --> Defaults["Build defaults and env overrides"]
    Command["Typer command"] --> Selections["Validate flags, preferences, prompts"]
    Selections --> RunConfig["Build run config"]
    RunConfig --> Construct["Construct TradingAgentsGraph"]
    Construct --> Clients["Create quick and deep clients"]
    Construct --> Workflow["Build GraphSetup workflow"]
    Command --> InitState["create_run_state"]
    InitState --> Identity["Resolve instrument identity, best effort"]
    InitState --> Portfolio["Render optional portfolio"]
    Identity --> State["Propagator initial AgentState"]
    Portfolio --> State
    State --> Invoke["stream or invoke graph"]
```

### 13.2 Analyst, tool and retrieval subflow

```mermaid
flowchart TD
    Start["Analyst subgraph starts"] --> Prompt["Build analyst-specific prompt"]
    Prompt --> Model["Quick-tier model"]
    Model --> Calls{"Tool calls returned?"}
    Calls -->|No| Report["Write report field"]
    Calls -->|Yes| Bound{"Tool rounds remaining?"}
    Bound -->|Yes| ToolNode["ToolNode: only analyst TOOLS"]
    ToolNode --> Date["Inject ticker and clamp date"]
    Date --> Vendor["Router or direct source"]
    Vendor --> Result["Format source result"]
    Result --> Model
    Bound -->|No| Wrap["Request report without more tools"]
    Wrap --> Report
    Report --> Finish["Return only analyst report to parent"]
```

### 13.3 Research and trader decision

```mermaid
flowchart TD
    Reports["Analyst report fields"] --> Bull["Bull Researcher"]
    Bull --> Bear["Bear Researcher"]
    Bear --> Check{"Debate count reached?"}
    Check -->|No| Bull
    Check -->|Yes| Research["Deep-tier Research Manager"]
    Research --> TypedPlan["ResearchPlan or free-text plan"]
    TypedPlan --> Trader["Quick-tier Trader"]
    Trader --> Proposal["TraderProposal or free-text proposal"]
    Proposal --> Risk["Risk debate input"]
```

### 13.4 Risk evaluation, final decision and propagation

```mermaid
flowchart TD
    Proposal["Trader proposal and reports"] --> Agg["Aggressive Analyst"]
    Agg --> Cons["Conservative Analyst"]
    Cons --> Neutral["Neutral Analyst"]
    Neutral --> Limit{"Risk count reached?"}
    Limit -->|No| Agg
    Limit -->|Yes| PM["Deep-tier Portfolio Manager"]
    PM --> Schema{"Structured output available?"}
    Schema -->|Yes| Typed["PortfolioDecision rating"]
    Schema -->|No or error| Text["Free-text fallback and rating parse"]
    Typed --> Output["final_trade_decision and final_rating"]
    Text --> Output
    Output --> Persist["Record state and memory"]
    Persist --> Present["CLI or saved report"]
```

### 13.5 Memory/reflection functional flow

```mermaid
flowchart TD
    Start["Memory Log starts beside analysts"] --> Due["Find pending decisions"]
    Due --> Prices["Fetch post-date closes and benchmark"]
    Prices --> Ready{"Full holding window traded?"}
    Ready -->|No| Pending["Keep pending for later"]
    Ready -->|Yes| Reflect["Quick-tier reflection"]
    Reflect --> Atomic["Lock and atomically update Markdown entry"]
    Atomic --> Lessons["Read lessons available by trade date"]
    Pending --> Lessons
    Lessons --> PM["Portfolio Manager consumes past_context"]
```

### 13.6 Function-by-function execution trace

The following traces use `file.py:line :: symbol` as an implementation
landmark. The line is the function/registration entry point, not a claim that
the whole function occupies one line. Steps follow the actual call order;
LangGraph-managed node scheduling is marked as framework dispatch.

#### Trace A — bare CLI invocation to graph execution

```mermaid
sequenceDiagram
    actor User
    participant App as cli/main.py analyze
    participant Run as cli/run.py run_analysis
    participant Config as cli/run.py _build_run_config
    participant Graph as TradingAgentsGraph
    participant Setup as GraphSetup.setup_graph
    participant State as Propagator.create_initial_state
    User->>App: tradingagents [flags]
    App->>Run: run_analysis(checkpoint, portfolio, flags)
    Run->>Config: selections and checkpoint
    Run->>Graph: construct with selected_analysts and config
    Graph->>Setup: setup_graph(selected_analysts, _memory_step)
    Run->>Graph: create_run_state(ticker, date, asset_type, portfolio)
    Graph->>State: initialize AgentState fields
    Run->>Graph: begin_checkpoint then stream_run(checkpoint_input)
    Graph-->>Run: graph stream messages and state deltas
    Run->>Graph: record_decision(merged final_state)
```

| Step | Call and source trace | Input -> output / side effect |
|---|---|---|
| A1 | `cli/main.py:37 :: analyze()` | Typer options and callback; if no subcommand, optional portfolio JSON is loaded and `run_analysis()` is called |
| A2 | `cli/run.py:99 :: run_analysis()` | Checks headless unanswered setup; resolves selections, assembles config and selected analyst keys |
| A3 | `cli/run.py:59 :: _build_run_config()` | `DEFAULT_CONFIG` plus prompt selections; selected models/providers are set; explicit CLI checkpoint overrides config only when supplied |
| A4 | `cli/run.py:123 :: TradingAgentsGraph(...)` | Constructs graph with ordered analyst keys, run config, callbacks |
| A5 | `tradingagents/graph/trading_graph.py:54 :: TradingAgentsGraph.__init__()` | Binds config, creates directories and clients, creates memory/routers, builds and compiles workflow |
| A6 | `tradingagents/graph/setup.py:109 :: GraphSetup.setup_graph()` | Builds analyst specs and factories, registers selected analyst subgraphs, managers and conditional routes |
| A7 | `cli/run.py:~200 :: graph.create_run_state(...)` and `tradingagents/graph/trading_graph.py:293 :: create_run_state()` | Resolves ticker identity and optional portfolio rendering before returning initial state |
| A8 | `tradingagents/graph/propagation.py:13 :: Propagator.create_initial_state()` | Initializes `messages`, ticker/date/context, empty report fields and debate-state counters |
| A9 | `tradingagents/graph/trading_graph.py:192 :: begin_checkpoint()` and `:406 :: stream_run()` | Optional SQLite checkpointer; calls LangGraph `stream(..., subgraphs=True)` with run-scoped config |
| A10 | `cli/run.py:241 :: graph.stream_run(...)` | Consumes message/task/value stream, updates Rich display, accumulates top-level state deltas |
| A11 | `cli/run.py:353 :: graph.record_decision()` | Writes final JSON state and pending decision to memory; successful completion clears checkpoint |
| A12 | `cli/run.py:426 :: _offer_reports()` -> `tradingagents/reporting.py:92 :: write_report_tree()` | Optional Markdown/HTML report and browser presentation |

`cli/run.py:~200` above is the block creating the state, not a stable
function declaration. The stable function-level anchors are
`tradingagents/graph/trading_graph.py:293 :: create_run_state()` and
`tradingagents/graph/propagation.py:13 :: create_initial_state()`.

#### Trace B — graph construction and the analyst/tool/data return path

```mermaid
flowchart TD
    Select["build_analyst_execution_plan\nanalyst_execution.py:49"] --> Spec["AnalystNodeSpec: agent_node, report_key, tools"]
    Spec --> Subgraph["_analyst_graph\nsetup.py:53"]
    Subgraph --> Agent["agent node calls factory closure"]
    Agent --> Turn["take_turn\nanalysts/turn.py:13"]
    Turn -->|tool_calls| Tools["ToolNode(spec.tools)\nsetup.py"]
    Tools --> ToolFn["get_stock_data / get_indicators / get_news\ntools.py:17 / 40 / 166"]
    ToolFn --> Router["route_to_vendor\nrouter.py:217"]
    Router --> Vendor["VENDOR_METHODS dispatch\nrouter.py:108"]
    Vendor --> Result["formatted result / sentinel"]
    Result --> Turn
    Turn -->|report| Report["report_key returned by analyst subgraph"]
    Report --> Parent["AgentState report field"]
```

| Trace step | Evidence and actual handoff |
|---|---|
| B1 | `tradingagents/graph/analyst_execution.py:49 :: build_analyst_execution_plan()` maps selected keys to exact node names, report keys and tool tuples; empty/unknown selections raise `ValueError`. |
| B2 | `tradingagents/graph/setup.py:53 :: _analyst_graph()` wraps the factory-produced node in a private `StateGraph`; no-tool analysts end directly, tool analysts register `ToolNode(list(spec.tools))`. |
| B3 | The analyst factory builds its prompt, calls `take_turn(prompt, llm, TOOLS, state["messages"])`, then returns its report key. See `market_analyst.py:15`, `news_analyst.py:21`, `fundamentals_analyst.py:23`; sentiment uses prefetch and structured output at `sentiment_analyst.py:47`. |
| B4 | `tradingagents/agents/analysts/turn.py:13 :: take_turn()` binds only the provided tool tuple. With tool calls, it returns an empty report while the subgraph routes to `tools`; without tool calls, the response content becomes report text. |
| B5 | Example market route: `agents/tools.py:17 :: get_stock_data()` receives injected `company_of_interest` and `trade_date`, then `as_of_window()` and calls `route_to_vendor("get_stock_data", ...)`. `get_indicators()` at `:40` calls the router per normalized indicator; `get_news()` at `:166` clamps its window first. |
| B6 | `tradingagents/dataflows/router.py:217 :: route_to_vendor()` gets the registered method mapping, resolves tool/category vendor order, invokes vendor functions, classifies no-data/unavailable errors and returns formatted data or sentinel. `VENDOR_METHODS` is registered at `router.py:108`. |
| B7 | Result text returns to the analyst LLM as a `ToolMessage`; the next model turn either requests another registered tool or emits a report. At `max_tool_rounds`, `_analyst_graph()` calls `wrap_up` and ends even if the LLM again asks for tools. |
| B8 | Private analyst subgraph returns only its declared output-schema report field to the parent; independent analysts therefore write separate report fields. LangGraph executes the first-step analyst nodes in parallel and waits at the barrier before Bull Researcher. |

Sentiment is the significant exception to the B4-B7 tool loop: it directly
fetches Yahoo news, StockTwits and Reddit before its LLM call
(`sentiment_analyst.py:47-114`); those feeds are not dispatched through
`route_to_vendor()`.

#### Trace C — exact discussion loops and counters

```mermaid
sequenceDiagram
    participant Bull as Bull Researcher
    participant Router as ConditionalLogic.should_continue_debate
    participant Bear as Bear Researcher
    participant Manager as Research Manager
    participant Trader
    participant Agg as Aggressive Analyst
    participant RiskRouter as ConditionalLogic.should_continue_risk_analysis
    participant Cons as Conservative Analyst
    participant Neutral as Neutral Analyst
    participant PM as Portfolio Manager
    Bull->>Router: count and current_response
    Router->>Bear: next speaker if under limit
    Bear->>Router: count and current_response
    Router->>Bull: next speaker if under limit and last response was Bear
    Router->>Manager: after 2 * max_debate_rounds turns
    Manager->>Trader: investment_plan
    Trader->>Agg: trader_investment_plan
    Agg->>RiskRouter: count and latest_speaker
    RiskRouter->>Cons: next after Aggressive
    Cons->>RiskRouter: count and latest_speaker
    RiskRouter->>Neutral: next after Conservative
    Neutral->>RiskRouter: count and latest_speaker
    RiskRouter->>Agg: next after Neutral if under limit
    RiskRouter->>PM: after 3 * max_risk_discuss_rounds turns
```

| Loop event | Implementation trace | State transition / route |
|---|---|---|
| C1 Research opening | `setup.py:166` links first-step barrier to `"Bull Researcher"`; `bull_researcher.py:9` creates node | Bull appends argument, sets `current_response` prefixed `"Bull Analyst:"`, increments `count` |
| C2 Research routing | `conditional_logic.py:12 :: should_continue_debate()` | If `count >= 2 * max_debate_rounds`, returns `"Research Manager"`; else response prefix `"Bull"` routes Bear, otherwise routes Bull |
| C3 Bear turn | `bear_researcher.py:9 :: create_bear_researcher()` | Appends bear argument, updates `current_response`, increments same counter; conditional edge on Bear runs same router |
| C4 Plan and proposal | `research_manager.py:14 :: create_research_manager()` then `trader.py:20 :: create_trader()` | RM writes `investment_plan`; direct edges from RM -> Trader -> Aggressive |
| C5 Risk routing | `conditional_logic.py:23 :: should_continue_risk_analysis()` | Count threshold `3 * max_risk_discuss_rounds` routes PM; otherwise latest speaker Aggressive -> Conservative, Conservative -> Neutral, else -> Aggressive |
| C6 Risk state updates | `aggressive_debator.py:10`, `conservative_debator.py:10`, `neutral_debator.py:10` | Each appends to its role history and shared history, changes `latest_speaker`, increments count |
| C7 End | `setup.py:185 :: workflow.add_edge("Portfolio Manager", END)` | PM output is the final graph node result |

With defaults (`max_debate_rounds=1`, `max_risk_discuss_rounds=1`), the exact
execution is Bull -> Bear -> Research Manager, then Trader -> Aggressive ->
Conservative -> Neutral -> Portfolio Manager. Higher depths repeat the same
speaker pattern until the counter comparison succeeds. The path maps in
`setup.py:170-184` map every router string to an existing node.

#### Trace D — final decision, rating and result propagation

```mermaid
flowchart TD
    Plan["investment_plan"] --> Trader["create_trader\ntrader.py:20"]
    Market["market_report if present"] --> Trader
    Portfolio["portfolio_context"] --> Trader
    Trader --> Proposal["trader_investment_plan"]
    Proposal --> Risk["risk_debate_state histories"]
    Risk --> PM["create_portfolio_manager\nportfolio_manager.py:23"]
    Plan --> PM
    Past["past_context from Memory Log"] --> PM
    PM --> Structured{"invoke_structured succeeds?"}
    Structured -->|Yes| Render["render_pm_decision"]
    Structured -->|No| Fallback["plain llm.invoke then parse_rating"]
    Render --> Final["final_trade_decision + final_rating"]
    Fallback --> Final
    Final --> Persist["record_decision"]
    Persist --> Json["TradingAgentsStrategy_logs JSON"]
    Persist --> MemoryLog["TradingMemoryLog.store_decision"]
    Final --> Report["write_report_tree, when requested"]
```

| Step | Evidence and output |
|---|---|
| D1 | `tradingagents/agents/trader/trader.py:20 :: create_trader()` reads research plan, optional technical report and portfolio context; writes `trader_investment_plan`. |
| D2 | The risk nodes write `risk_debate_state`; after the counter limit the graph calls `portfolio_manager.py:23 :: create_portfolio_manager()`. |
| D3 | PM reads risk debate, research plan, Trader proposal, prior lessons and portfolio context; `invoke_structured()` yields typed `PortfolioDecision`, rendered with rating, summary, thesis, optional target and horizon. |
| D4 | If the structured call fails/returns no parsed result, PM calls the base LLM and `parse_rating()`; an unreadable or conflicting labeled rating becomes `REVIEW`. |
| D5 | `tradingagents/graph/trading_graph.py:358 :: record_decision()` calls `_log_state()` then `TradingMemoryLog.store_decision()` if there is final decision text; missing decision text is warned and not stored as memory. |
| D6 | `_log_state()` at `trading_graph.py:437` writes a UTF-8 JSON snapshot under a `safe_ticker_component()` path. The Markdown decision log has an idempotency guard and is locked. |
| D7 | CLI asks whether to save/display; `cli/run.py:426 :: _offer_reports()` calls `TradingAgentsGraph.save_reports()`, which delegates to `reporting.py:92 :: write_report_tree()` and optionally the HTML writer. |

`TradingAgentsGraph.propagate()` executes the non-streaming API path and returns
`(final_state, run_rating(final_state))`; CLI streaming instead merges per-node
state deltas and calls `record_decision()` itself. Thus callers using `propagate`
get persistence through `_run_graph()`, while CLI uses its own stream/persist
path to drive the live display.

#### Trace E — memory settlement and later lesson injection

| Step | Trace |
|---|---|
| E1 | Graph registers `Memory Log` as a first-step node in `setup.py:159-166`; `TradingAgentsGraph._memory_step()` starts settlement concurrently with analysts. |
| E2 | `_memory_step()` calls `settle_all_pending(wait=False)` and `memory_log.get_past_context(ticker, as_of=...)`; settlement/read errors are caught, logged and surfaced in `memory_note`, while the graph continues. |
| E3 | `memory/settlement.py:114 :: settle_pending()` loads pending records under `memory_log.settling()` lock; `fetch_returns()` at `:52` fetches closes after decision date and benchmark closes, requires the full holding period, and calculates raw/alpha returns. |
| E4 | Once the horizon is complete, settlement calls `Reflector.reflect_on_final_decision()` and `update_with_outcome()`; failed price/reflection leaves the entry pending for retry on a later pass. |
| E5 | `memory/log.py:93 :: get_past_context()` returns settled same-ticker/cross-ticker lessons; historical run as-of filtering requires `resolved <= trade_date`; PM is the only decision agent prompt wired to read the lessons. |

Evidence: `tradingagents/graph/setup.py:159-166`;
`tradingagents/graph/trading_graph.py:308 :: _memory_step()`;
`tradingagents/memory/settlement.py:52 :: fetch_returns()` and
`:114 :: settle_pending()`; `tradingagents/memory/log.py:32 :: store_decision()`,
`:93 :: get_past_context()`, `:134 :: update_with_outcome()`;
`tradingagents/agents/managers/portfolio_manager.py:23`.

#### Trace F — separate typed candle/Postgres subsystem

```mermaid
flowchart LR
    CLI["candles-backfill\ncli/main.py:417"] --> Resolve["instrument lookup in Postgres"]
    Resolve --> Provider["DhanProvider or YahooProvider"]
    Provider --> Backfill["market.backfill.backfill"]
    Backfill --> Validate["market.validate.validate_candles"]
    Validate --> Upsert["store.candles.upsert_candles"]
    Upsert --> PG[("market.candle and ops.candle_fetch")]
    PG --> Show["candles-show and market.aggregate.aggregate"]
    PG --> Optional["Optional dataflows/vendors/postgres.py graph vendor"]
```

`candles-backfill` and `candles-show` are direct commands: they resolve
instrument IDs from Postgres, then use Dhan or Yahoo provider adapters. Backfill
clamps range to now, chunks provider fetches, validates OHLC/session/alignment
and completeness, stores accepted candles and a fetch audit row. `candles-show`
reads stored intervals and can aggregate longer timeframes. The Postgres vendor
can also be selected by the graph's data router, but is not the shipped default.

Evidence: `cli/main.py:417 :: candles_backfill()` and `:499 :: candles_show()`;
`tradingagents/market/backfill.py:43 :: backfill()`;
`tradingagents/market/validate.py:133 :: validate_candles()`;
`tradingagents/store/candles.py:28 :: upsert_candles()`;
`tradingagents/market/aggregate.py:57 :: aggregate()`;
`tradingagents/dataflows/vendors/postgres.py`.

### 13.7 Trace matrix: state ownership through the call chain

| State item | Created/initial writer | Mutating writer | Read sites / final destination |
|---|---|---|---|
| `messages` | `Propagator.create_initial_state()` | Analyst subgraph model/tool results; Trader and Sentiment append messages | Analyst private graph and CLI message renderer |
| Analyst reports | Empty report fields in initial state | Matching selected analyst node | Bull/Bear, risk agents, Trader market grounding, final report |
| `investment_debate_state` | `Propagator.create_initial_state()` | Bull/Bear each replace debate mapping and increment count; Research Manager sets final current response | Conditional router, researchers, Research Manager, serialized final state |
| `investment_plan` | Not initialized in initial state | Research Manager | Trader and Portfolio Manager |
| `trader_investment_plan` | Not initialized in initial state | Trader | Three risk agents and Portfolio Manager |
| `risk_debate_state` | `Propagator.create_initial_state()` | Each risk agent replaces mapping/count; PM marks judge | Risk router, PM, serialized final state |
| `past_context`, `memory_note` | Empty defaults in initial state | `TradingAgentsGraph._memory_step()` | PM reads `past_context`; report header reads note |
| `final_trade_decision`, `final_rating` | Not initialized | Portfolio Manager | `run_rating()`, CLI, JSON state log, memory log, report writer |
| Checkpoint | Created only when enabled | LangGraph checkpointer after graph steps | Resume by thread ID; cleared after successful run |

Evidence: `tradingagents/agents/state.py :: AgentState`;
`tradingagents/graph/propagation.py:13 :: create_initial_state()`;
`tradingagents/graph/conditional_logic.py`; agent factory symbols cited above;
`tradingagents/graph/checkpointer.py:28 :: thread_id()`.

Functional decisions: `bind_structured()` logs when schema binding is
unsupported; `invoke_structured()` treats failed/empty parsing as a miss, then
`invoke_structured_or_freetext()` retries plain LLM invocation. `take_turn()`
binds analyst tools until wrap-up; at the limit, previous tool calls/results
are flattened to text for a no-tools report turn. `TraderProposal` fields
sanitize optional numeric values by dropping nullish, percentage and
non-single-number text. PM uses its structured rating directly; free-text
fallback parses the explicit decision label and returns `REVIEW` if unclear.

Evidence: `tradingagents/__init__.py`; `cli/run.py :: run_analysis()`;
`tradingagents/graph/propagation.py`; `tradingagents/graph/setup.py ::
_analyst_graph()`; `tradingagents/agents/analysts/turn.py :: take_turn()`;
`tradingagents/agents/structured.py`; `tradingagents/agents/schemas.py`;
`tradingagents/agents/managers/portfolio_manager.py ::
create_portfolio_manager()`; `tradingagents/agents/rating.py`.

## 14. Security Architecture

This is a defensive, code-based review. The product surface inspected is a
single-user local CLI/library plus a local market-data store; no server-side
authentication boundary or order execution API was found. Severity below is
relative to that scope and does not imply a deployed internet-facing service.

### 14.1 Security implemented in current code

| Control | Asset/mechanism | Limitations and evidence |
|---|---|---|
| Secret environment loading | `.env` and `.env.enterprise` loaded without overwriting existing environment values | Project-local secret storage remains the operator's responsibility; `tradingagents/__init__.py :: load_dotenv` |
| API key entry | Password prompt, `.env` create/tighten to mode 0600, set key and export to process | Mode behavior depends on filesystem/OS semantics; `cli/prompts.py :: ensure_api_key()` |
| ChatGPT sign-in | PKCE/state/nonce, loopback listener bound to `127.0.0.1`, ID token signature/issuer/audience/expiry checks, tokens in owner-readable file, refresh lock | Local token file is not encrypted; `tradingagents/llm_clients/chatgpt_auth.py :: sign_in()`, `_validated_claims()`, `_write()` |
| Endpoint pinning for plan auth | ChatGPT provider pins API base URL and rejects configured alternate endpoint | Other compatible endpoint URLs are user-configurable; `llm_clients/openai_client.py :: ProviderSpec`, `check_endpoint()` |
| Secret redaction | Postgres URL password redaction/scrubbing; Alpha Vantage and shared GET paths scrub query secrets; Dhan errors attempt token redaction | Router logs raw exception strings from vendors; not every provider's error can be proven scrubbed |
| Input and path constraints | Ticker/date/analyst validation; safe ticker component used for paths/checkpoints; Pydantic portfolio/schema validation; parameterized SQL values | Not a general validation layer for all LLM/provider output or configuration URLs |
| Network request safety | Many first-party requests use timeouts and `raise_for_status`; SDK retry budget and some provider throttling/backoff | Timeouts/retries are not uniform across every SDK/path; custom endpoints can be plain HTTP |
| Date integrity | `as_of` and `as_of_window` clamp tool requests; historical current-profile/undated vendor data withheld; SEC statements are filing-date aware | Not every source archives historical content; sentiment text-feed coverage remains limited |
| Tool restriction | Analyst `ToolNode` contains only that analyst's declared read tools; downstream decision agents have no tools | No general prompt-injection defense; allowed tools still permit outbound read requests |
| Local-file integrity | Cache writes use sibling temp plus atomic replace and file locks; memory updates lock and atomically replace | Files are plaintext and trust local filesystem permissions |
| HTML output | CommonMark rendered with raw HTML/images disabled, inline styles, no script and restrictive CSP | Does not protect raw Markdown, JSON or CLI log output |
| Financial-safety behavior | No order placement; PM rating parser returns non-tradeable `REVIEW` for ambiguous ratings | LLM recommendations remain probabilistic; no suitability or execution safeguards |

No authentication or authorization for a remote user, tenant isolation, secrets
vault, encryption-at-rest, centrally enforced network allowlist, prompt
injection classifier, tool-call spend/rate budget, or end-to-end audit trail
was verified in the inspected implementation. These may be unnecessary for a
local CLI, but they become requirements before exposing a shared service.

### 14.2 Security gaps and prioritized recommendations

| ID / severity | Threat scenario and affected component | Impact / preconditions | Recommended location and validation |
|---|---|---|---|
| SEC-01 / Medium | Untrusted news, social posts or vendor text is embedded in analyst prompts; a prompt-injection string can influence the report or request additional allowed read tools. `agents/analysts/*`, `agents/tools.py` | Requires malicious/contaminated upstream content; can distort a financial analysis, but graph tools are read-only and no order execution exists | Delimit and label retrieved data as untrusted, add explicit instruction hierarchy and tool-call policy/allowlist validation; test adversarial source strings cannot trigger out-of-scope actions |
| SEC-02 / Medium | Local checkpoint DB, JSON state logs, memory log, report files and CLI message/tool log contain analysis and potentially sensitive holdings/context in plaintext | Requires local account/filesystem access or backup exposure; can expose strategy, holdings or generated content | Document data classification/retention, offer optional encryption and restrictive file permissions, redact stored tool args; test file permissions, log redaction and deletion lifecycle |
| SEC-03 / Medium | Router logs raw provider exception text; a vendor or SDK may include a URL/token in an exception | A provider error containing a credential is logged; cross-vendor scrub coverage is incomplete | Centralize secret-aware exception sanitation at router/log boundaries; tests inject synthetic key-bearing exceptions and assert logs exclude key |
| SEC-04 / Low | User-configurable compatible LLM URL can be non-TLS or direct a process to an unintended endpoint | Requires untrusted local configuration or environment; prompts and portfolio context can be sent to that endpoint | Warn/restrict non-loopback HTTP or require explicit opt-in; add tests for endpoint scheme and host policy; preserve local Ollama use case |
| SEC-05 / Low | Retry loops, concurrent Jev per-post requests and model tool rounds can amplify load/cost | Requires large input/feed or repeated transient failures; local denial-of-service/cost pressure rather than direct code execution | Add run-wide request/deadline/token budget, bound concurrent work by configuration, document retry multiplication; test upper bounds and cancellation |
| SEC-06 / Informational | CLI/library scope has no authz, tenant boundary or API service; this is a mismatch only if deployed as multi-user service | No remote service was found in current runtime; risk becomes material only after exposure | Keep CLI/local scope explicit; before adding a service, define identity, authorization, tenant-isolated state and secrets model; add API-boundary tests |
| SEC-07 / Informational | Python dependencies have lower bounds but no lockfile was found | Resolution can vary over time; no supply-chain incident is established from source inspection | Generate/maintain reproducible lock or constraints, review provenance and automated dependency alerts; validate clean install and SBOM |

STRIDE mapping: SEC-01 is tampering/information integrity; SEC-02/03 are
information disclosure; SEC-04 is information disclosure/egress control;
SEC-05 is denial of service; SEC-06 is spoofing/elevation boundary if a server
is later added; SEC-07 is supply-chain integrity. OWASP LLM concerns center on
prompt injection, untrusted output and excessive agency, mitigated partially by
read-only scoped tools but not eliminated. No exploit procedure is included.

Evidence: `tradingagents/agents/analysts/market_analyst.py`,
`sentiment_analyst.py`; `tradingagents/agents/tools.py`;
`tradingagents/graph/setup.py :: _analyst_graph()`; `cli/run.py ::
save_message_decorator()`; `tradingagents/graph/trading_graph.py ::
_log_state()`; `tradingagents/graph/checkpointer.py`;
`tradingagents/dataflows/router.py :: route_to_vendor()`;
`tradingagents/llm_clients/chatgpt_auth.py`; `tradingagents/store/db.py`;
`tradingagents/report_html.py :: render_report()`;
`tradingagents/agents/rating.py :: parse_rating()`.

## 15. Responsibility Mapping

| Component | Inputs -> processing -> outputs | State read/written; consumer | Failure handling / evidence |
|---|---|---|---|
| CLI selection | Flags/env/preferences/prompts -> validate and normalize -> run selections | No graph state; Run coordinator | Invalid values exit before run; `cli/selections.py`, `cli/prompts.py` |
| `TradingAgentsGraph` | Config, date, ticker, portfolio -> clients/graph/state/checkpoint -> final state/rating | Owns full `AgentState`; CLI, reports, memory | Date validated; graph errors surface; memory substep is isolated; `graph/trading_graph.py` |
| Market Analyst | Ticker/date -> select indicators and inspect OHLCV -> technical report | Reads identity/date/messages; writes `market_report`; researchers/Trader | Tool round cap and vendor errors; `agents/analysts/market_analyst.py` |
| Sentiment Analyst | Ticker/date -> fetch three sources, optional screen, synthesize | Reads ticker/date/context; writes `sentiment_report`; research/risk | Source helpers provide placeholders/unscreened fallback; `sentiment_analyst.py`, `post_screen.py` |
| News Analyst | Ticker/date -> scoped/global news, macro and prediction data -> report | Writes `news_report`; research/risk | Router semantics; `news_analyst.py`, `dataflows/router.py` |
| Fundamentals Analyst | Ticker/date -> vendor statements/profile/insiders -> report | Writes `fundamentals_report`; research/risk | Historical withholding; `fundamentals_analyst.py`, `date_window.py` |
| Bull/Bear | Reports/debate -> successive arguments -> debate map | Reads reports/debate; writes histories/count/current response; each other and manager | Bounded by router; corresponding researcher modules |
| Research Manager | Debate -> typed/free-text recommendation and actions | Reads debate; writes `investment_plan`; Trader/PM | Structured call may fallback; `managers/research_manager.py`, `structured.py` |
| Trader | Plan, market and portfolio context -> proposed action/levels | Writes `trader_investment_plan`; risk team/PM | Optional numeric fields coerced; `trader/trader.py`, `schemas.py` |
| Risk analysts | Reports, portfolio and Trader proposal -> three risk positions | Reads/writes `risk_debate_state`; PM | Bounded by router; `risk_mgmt/*.py` |
| Portfolio Manager | Risk history, plans, lessons and portfolio -> final rating/thesis | Writes `final_trade_decision`, `final_rating`; output/memory | Structured or parsed fallback; ambiguous rating -> REVIEW |
| Memory Log | Ticker/date -> settle old entries/read lessons -> context/note | Reads/writes memory file; PM consumes context | Exceptions logged; run continues; `_memory_step()`, `memory/log.py` |
| Market backfill | Provider candles/date/session -> validate/chunk/upsert/fetch log | Postgres `market` and `ops`; `candles-show` and optional Postgres vendor | Vendor/DB failures surfaced to command; `market/backfill.py` |

## 16. Error Handling, Resilience, and Observability

- LLM SDK clients receive configured retry budgets where supported; Google
  defaults to a 600-second request timeout, while other clients rely partly on
  SDK behavior/configuration. Structured decision calls log and retry once as
  free text on any structured invocation exception.
- Analyst tool-call loops are bounded by `max_tool_rounds`; overall graph has
  `max_recur_limit`. Debate loops are bounded by round counters.
- Router attempts configured vendors for unavailable/no-data cases. Optional
  macro/market-probability categories can return sentinel text; essential data
  can raise. Social fetchers and Jev screening can return placeholders or keep
  unscreened posts; this preserves continuation but reduces evidence quality.
- `Memory Log` traps settlement and memory-read exceptions, preserves analysts'
  work and returns a report note. Backtest catches failures per ticker/date cell
  and settlement pass. CLI command-level handlers print escaped errors and
  exit; report-save failures are displayed without undoing a completed run.
- Checkpoint resume uses thread identity from ticker/date/run signature;
  failures before completion keep saved progress; successful runs delete the
  matching checkpoint. Per-ticker SQLite files reduce writer contention.
- Observability consists of Python logging, Rich progress, message/tool logs,
  callback token/time statistics, run settings in reports and JSON state logs.
  No metrics backend, distributed tracing, central audit log or provider
  health dashboard was found.

Evidence: `tradingagents/llm_clients/factory.py :: build_llm_kwargs()`;
`tradingagents/agents/structured.py :: invoke_structured()`;
`tradingagents/graph/setup.py :: _analyst_graph()`;
`tradingagents/graph/trading_graph.py :: _memory_step()`, `stream_run()`;
`tradingagents/backtest.py :: run_backtest()`; `cli/run.py`;
`cli/stats_handler.py`.

## 17. Tests and Architectural Validation

The inventory contains 103 test files; `pyproject.toml` configures pytest to
exclude the `integration` marker by default. Names and contents show coverage
for core graph/analyst execution, routes and state, CLI paths and configuration,
provider adapters, point-in-time integrity, storage, cache handling, structured
outputs, dates, ticker validation, and reports. Representative cross-checks:

- Graph and control flow: `test_graph_end_to_end.py`,
  `test_analyst_execution.py`, `test_debate_opening.py`,
  `test_risk_router_path_map.py`.
- CLI/config/resume: `test_cli_commands.py`, `test_cli_config_precedence.py`,
  `test_cli_headless.py`, `test_checkpoint_lifecycle.py`,
  `test_checkpoint_resume.py`.
- Data integrity and routing: `test_vendor_routing.py`,
  `test_tool_date_enforcement.py`, `test_news_lookahead.py`,
  `test_social_lookahead.py`, `test_fundamentals_lookahead.py`,
  `test_statement_knowledge_time.py`, `test_no_data_handling.py`.
- Providers/security-adjacent: `test_api_key_env.py`, `test_get_scrubbed.py`,
  `test_safe_ticker_component.py`, `test_chatgpt_auth.py`,
  `test_postgres_vendor.py`, `test_dhan_market.py`.
- Typed market/store: `test_candle_validate.py`, `test_market_calendar.py`,
  `test_aggregate.py`, `test_cache_writes.py`, `test_store_unit.py`,
  `test_store_integration.py`.
- Decision/output: `test_structured_agents.py`, `test_structured_agent_prompts.py`,
  `test_rating_integrity.py`, `test_reporting.py`, `test_report_html.py`,
  `test_backtest.py`.

The README's high-level team description is consistent with the factories and
graph registration. Its design-level descriptions should not override direct
code behavior; the separate India F&O architecture document explicitly contains
future-state proposals. This analysis did not execute live integration tests;
external coverage, all 103 test files, and transitive dependencies were not
re-run as part of this documentation task.

Evidence: `pyproject.toml :: [tool.pytest.ini_options]`; the test files listed
above; `README.md`; `INDIA_FNO_ARCHITECTURE.md`.

## 18. Risks, Technical Debt, and Recommendations

| Priority / complexity | Problem and evidence | Recommendation |
|---|---|---|
| Immediate / Small | External text is prompt input; no dedicated prompt-injection control is implemented (`sentiment_analyst.py`, analyst tools) | Treat every source block as untrusted, tighten tool policy, and add adversarial fixture tests |
| Immediate / Small | Run logs/checkpoints/memory include model content and optional portfolio context in local plaintext (`cli/run.py`, graph state/memory) | Document sensitive contents and retention; redact tool args; apply restrictive file mode where supported |
| Short term / Small | Router exception text is logged, while secret scrubbing differs by provider (`router.py`) | Sanitize exception messages centrally and assert no synthetic secrets reach logs |
| Short term / Medium | Dhan/Postgres typed candle path and graph data tools are separate; defaults use Yahoo and graph router does not register Dhan | If India F&O analysis is intended, add a narrowly typed Postgres/Dhan data adapter to graph tools and validate end-to-end PIT behavior before making it default |
| Short term / Medium | Data coverage varies and some feeds cannot reproduce historical inputs (`date_window.py`, social adapters, README) | Persist source timestamps/raw normalized inputs with clear licensing/retention, or mark outcomes not repeatable when coverage is missing |
| Medium term / Medium | Retry budget is per SDK/path; nested retries and concurrent screening can produce uneven total time/cost | Add run-wide deadline, request/concurrency budgets and cancellation propagation |
| Medium term / Medium | No reproducible dependency lock; broad lower bounds permit future resolver drift (`pyproject.toml`) | Adopt lock/constraints and automated dependency provenance/vulnerability review |
| Long term / Large | Local CLI/store is not a multi-user service and has no authz/tenant model | If adding web/API access, design identity, tenant isolation, secrets and audit model before serving users |
| Long term / Medium | “Backtest” measures rating direction and alpha on grid cells, not fills, costs, leverage or position evolution (`backtest.py`) | Keep nomenclature/limitations explicit; build a separate deterministic simulator only if execution-quality evaluation is in scope |

These are recommendations, not features currently claimed as implemented.

## 19. Evidence Appendix

### 19.1 File-to-component and important-symbol index

| Component | Evidence locations |
|---|---|
| Entry/config | `pyproject.toml :: [project.scripts]`; `tradingagents/__init__.py`; `tradingagents/default_config.py :: build_default_config()`; `cli/main.py :: app` |
| CLI/runtime | `cli/main.py :: analyze()`, `backtest()`, `candles_backfill()`, `candles_show()`; `cli/selections.py :: get_user_selections()`; `cli/run.py :: run_analysis()` |
| Graph | `tradingagents/graph/setup.py :: GraphSetup.setup_graph()`; `conditional_logic.py :: should_continue_debate()` and `should_continue_risk_analysis()`; `analyst_execution.py :: build_analyst_execution_plan()`; `propagation.py :: Propagator`; `trading_graph.py :: TradingAgentsGraph` |
| Agents/state | `tradingagents/agents/state.py :: AgentState`; analyst/researcher/risk/manager/trader factory files; `agents/schemas.py`; `agents/structured.py`; `agents/rating.py` |
| Data | `tradingagents/agents/tools.py`; `tradingagents/dataflows/router.py :: route_to_vendor()`; `dataflows/config.py :: run_config()`; `date_window.py`; all `dataflows/vendors/` provider modules |
| LLM | `tradingagents/llm_clients/factory.py`; `openai_client.py :: OPENAI_COMPATIBLE_PROVIDERS`; `api_key_env.py`; native clients; `chatgpt_auth.py` |
| Persistence/report | `tradingagents/graph/checkpointer.py`; `memory/log.py`; `memory/settlement.py`; `reporting.py`; `report_html.py`; `tradingagents/store/` |
| Typed market path | `tradingagents/market/models.py`; `provider.py`; `calendar.py`; `validate.py`; `aggregate.py`; `backfill.py`; `dataflows/vendors/dhan_market.py`; SQL migrations |
| Validation | `tests/test_graph_end_to_end.py`, `test_analyst_execution.py`, `test_tool_date_enforcement.py`, `test_vendor_routing.py`, `test_checkpoint_resume.py`, `test_store_unit.py`, provider/CLI/security-adjacent tests |

### 19.2 Registered agents and graph nodes

Registered agent factories: `create_market_analyst`,
`create_sentiment_analyst`, `create_news_analyst`,
`create_fundamentals_analyst`, `create_bull_researcher`,
`create_bear_researcher`, `create_research_manager`, `create_trader`,
`create_aggressive_debator`, `create_conservative_debator`,
`create_neutral_debator`, `create_portfolio_manager`. The graph also registers
`Memory Log` when supplied by `TradingAgentsGraph`. Analyst subgraphs register
their own `agent`, optional `tools`, and `wrap_up` nodes.

### 19.3 External integrations and credentials

| Integration | Code/API family | Credential/config evidence |
|---|---|---|
| Yahoo Finance | OHLCV, snapshots, statements, news, social sentiment headlines and settlement prices | `yfinance`; provider calls in `dataflows/vendors/yahoo/` |
| Alpha Vantage | Stock, technical indicators, fundamentals and news | `ALPHA_VANTAGE_API_KEY`; `vendors/alpha_vantage/` |
| SEC EDGAR | Company filings and point-in-time statements | `SEC_EDGAR_USER_AGENT`; `vendors/sec_edgar.py` |
| FRED | Macro time series | `FRED_API_KEY`; `vendors/fred.py` |
| Polymarket | Public prediction market discovery | `vendors/polymarket.py` |
| Reddit RSS / StockTwits | Social content | Direct feed functions; `vendors/reddit.py`, `stocktwits.py` |
| TypeSafe Jev | Optional social post screening | `TYPESAFE_API_KEY`, model/base URL; `agents/post_screen.py` |
| Dhan | Connection check, instrument CSV, historical market candles and option chain | `DHAN_ACCESS_TOKEN`, `DHAN_CLIENT_ID`; direct CLI/provider use |
| Postgres | Local typed instrument/candle store | `DATABASE_URL`; `store/db.py`, migrations |
| LLM providers | Native, compatible, local and sign-in APIs | `llm_clients/api_key_env.py`, provider clients and `.env.example` |
| AWS Bedrock | Converse client through optional `langchain-aws` | AWS bearer token or standard AWS credential chain and region |

### 19.4 Unused, optional, incomplete or unreachable paths

- Optional runtime routes: FRED and Polymarket; Jev screening; Bedrock extra;
  checkpoint resume; report HTML; portfolio context; selected analyst set.
- Implemented outside the default graph router: Dhan provider/instrument
  resolver, Yahoo typed provider, Reddit and StockTwits social feeds.
- Postgres vendor and Dhan provider are selectable/direct paths, not default
  graph providers. Dhan is absent from `VENDOR_METHODS`.
- SQL schemas `analysis` and `agents` are created by initial migration, but the
  checked-in migrations define instrument/candle/ops tables, not persistence
  for generated agent reports.
- `INDIA_FNO_ARCHITECTURE.md` and `INDIA_FNO_ROADMAP.md` describe a proposed
  larger platform and phases; do not treat future-state web, WebSocket,
  analytics, or agent integration as current behavior.
- No dynamic call path was found for order placement, live streaming ingestion
  service, web frontend/API, or scheduler.

### 19.5 Unresolved or bounded-confidence questions

- Provider SDK internals, remote service retention and rate limits were not
  independently audited; this document reports repository integrations only.
- Vendor fallbacks and historical completeness depend on current provider
  behavior; no live calls were made to verify external service availability.
- `.env` contents were intentionally not inspected. Only configuration code
  and example variable names are described.
- Third-party package transitive vulnerabilities and deployment host controls
  are outside this source-only architecture inspection.
- Where a behavior is dispatched by LangGraph or an external SDK, evidence is
  the graph registration/configuration and adapter code; runtime scheduling
  details not demonstrated by the repository are not asserted.
