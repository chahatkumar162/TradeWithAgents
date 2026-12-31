# TradingAgents → TradingLearningAI Data Capability Inventory

**Document status:** Inventory baseline v0.1  
**Reviewed:** 2026-11-11  
**Source documents:** `INDIA_FNO_ROADMAP.md`, `INDIA_FNO_ARCHITECTURE.md`, `TRADINGAGENTS_CODEBASE_ARCHITECTURE.md` and the project status context available during this review.  
**Purpose:** Identify data products TradingAgents already has or plans to produce, so TLAI reuses them instead of independently rebuilding the same integrations.

> Important: roadmap status is not the same as live availability. A module can be implemented but not live-verified, or planned but not yet producing data. This inventory does not imply that every listed product is currently populated in the database.

---

## 1. Executive decision

**Default rule: TradingAgents is the preferred market-data and trading-evidence producer; TLAI is the consumer and learning/research intelligence producer.**

TLAI should not independently connect to Dhan (or another market-data provider) for a capability that TradingAgents already supplies adequately. The same rule applies to all providers and data classes, not just Dhan.

TLAI may independently create:
- Educational content ingestion and source-linked knowledge.
- Knowledge graph, RAG and learning memory.
- Research-specific datasets, labels and features derived from authorized upstream data.
- Strategy research, ML training, inference and evaluation.
- New data acquisition only when a documented capability gap exists and ownership is agreed.

TradingAgents remains a separate repository and team. This document is a proposed consumer-side inventory; it does not authorize changes to that repository.

## 2. Status legend

| Status | Meaning |
|---|---|
| **Implemented — verified offline/local** | Code and focused tests exist; this does not necessarily prove live provider access or populated data |
| **Built — live verification pending** | Implementation exists, but real provider/live-market verification is still open |
| **Implemented — partial coverage** | Some supported sources/instruments or paths work; coverage is limited |
| **Planned** | Roadmap feature; do not design as an available feed yet |
| **Deferred / decision pending** | Explicitly postponed or dependent on a future decision |
| **Existing legacy path** | Present in the pre-existing TradingAgents graph, but not necessarily integrated with the newer India market-data store |

---

## 3. Current and existing data capabilities

### 3.1 Market reference and instrument data

| Data product | Content | TradingAgents status | TLAI action |
|---|---|---|---|
| Instrument master | Security IDs, exchange/segment, instrument type, trading symbol, underlying, expiry, strike, CE/PE, lot size, tick size | Implemented; Dhan instrument CSV resolver verified on a real file | Consume canonical instrument key and effective-date metadata; do not create another instrument master |
| Futures/option contract lookup | Actual contract IDs, expiries, strike and lot-size metadata | Implemented for resolver/lookup; live market-data access is a separate concern | Consume the resolved contract identity |
| Trading calendar | NSE/BSE/MCX holidays, sessions and special sessions | Implemented for 2026; some session details and later years need updates/verification | Consume calendar/session product; do not create a competing exchange calendar |
| Provider registry/interface | Provider-neutral normalized models and provider interface | Implemented offline; Dhan adapter is first provider | Consume normalized data and source metadata |

### 3.2 Price and market data

| Data product | Content | TradingAgents status | TLAI action |
|---|---|---|---|
| Historical candles | 1/5/15/25/60-minute and daily candles | Built; Dhan live check pending. Yahoo path has partial real-data verification | Consume stored candles with source and as-of metadata |
| Aggregated timeframes | Session-aligned intraday; weekly/monthly/quarterly/yearly/max from daily | Implemented and tested | Reuse aggregation output; do not recompute a second canonical bar series |
| Live feed | Dhan WebSocket ticker/quote/full/OI/previous-close packet decoding, stale/gap notices | Built offline; first live verification pending | Consume normalized ticks/quotes and feed-health/gap events when available |
| Tick recording and replay | Persist ticks, recorder health, replay recorded data | Built locally per roadmap context; actual live recording depends on successful live feed and recorder run | Consume recorded history and recording metadata; TLAI may create derived snapshots, not a competing recorder |
| Live candle engine | Build candles from recorded ticks and close candles by session/timeframe | Built locally per roadmap context; live data path must be verified | Consume canonical candles and their source/quality status |
| Provider fallback | Dhan/Yahoo source routing and typed no-data/unavailable semantics | Implemented in parts; provider coverage differs | Preserve original source per row; never silently mix feeds |

**Important limitations from roadmap:** Yahoo typed coverage is for indices and NSE/BSE equities, not full Indian F&O, option chains, OI or all intervals. Dhan historical/live/option-chain paths require Data API entitlement and live verification. Dhan's expired-option history must not be assumed to be a continuous fixed-contract history.

### 3.3 Deterministic technical and derivatives analytics

| Data product | Content | TradingAgents status | TLAI action |
|---|---|---|---|
| Technical indicators | EMA, RSI, ATR and related deterministic indicator snapshot | Implemented in phase 13 | Consume calculated values and calculation/version metadata |
| Support/resistance and levels | Swing levels and causal confirmation | Implemented in phase 14 | Consume levels and evidence references |
| Pattern events | Breakout/retest plus classical pattern detector library; versioned detector specs and confirmed-at timestamps | Implemented in phases 15–16; detector rules are first versions and not all predictive value is established | Consume structured events; do not build duplicate detectors by default |
| Futures basis | Spot/futures paired bars, basis %, annualized basis and z-score | Implemented in phase 17; live verification pending and local real futures candles were not yet present in the reviewed status | Consume observations and rule-version metadata |
| Price/OI interpretation | Long build-up, short build-up, short covering, long unwinding heuristics, roll distortion and missing-OI labels | Implemented as heuristic output in phase 17 | Preserve as heuristic, never relabel as actual participant ownership |
| Pattern evidence | Pivots, levels, bars, ATR distances, breakout trigger, invalidation and rule version | Implemented as structured event evidence | Use as supervised/research candidate only after independently defined labels and outcome measurement |

**Pattern guardrail:** Pattern events are deterministic heuristic detections, not validated profitable signals. The LLM agents discuss structured events; they do not inspect raw candles to detect chart patterns. Trust is evaluated through later scoreboard/outcome evidence.

### 3.4 Existing broad-market and legacy graph data

These are existing TradingAgents integrations or graph paths, but coverage may not match the future India F&O roadmap.

| Data product/source | Current role | Status / caveat | TLAI action |
|---|---|---|---|
| Yahoo Finance | Equity/index OHLCV, snapshots, statements/profile, news and settlement-related data | Existing legacy path; Indian coverage partial; some social/news data not point-in-time | Reuse only through an agreed normalized product; preserve provider and as-of limitations |
| Alpha Vantage | Stock, technical indicator, fundamental and news provider path | Existing optional provider; actual coverage/entitlement varies | Reuse where the existing router exposes a suitable product |
| SEC EDGAR | US company filings/statements | Existing; US-specific | TLAI should not ingest a duplicate unless its learning workflow requires a separate licensed/source-linked copy |
| FRED | US macro time series | Existing optional macro tool; US-focused | Reuse existing series; Indian macro is a planned gap |
| Polymarket | Public prediction-market discovery | Existing optional path | Optional contextual evidence, not market price truth |
| Reddit / StockTwits | Social content and sentiment | Existing legacy sentiment inputs; US-centric and not point-in-time per roadmap | Treat as low-weight, time-limited qualitative evidence; India coverage is not assumed |
| TypeSafe Jev | Optional social-post screening | Existing optional integration | Not a canonical data source |
| LLM provider data | Agent reasoning over fetched evidence | Existing LLM client factory | TLAI has its own learning/reasoning use case; provider credentials and budgets remain separately governed |

The older graph's news/sentiment/fundamentals coverage is not equivalent to the planned India news, macro and F&O context stores.

---

## 4. Future TradingAgents data products (planned roadmap)

These are important because TLAI should design future consumers for them, but must not assume they exist today.

### 4.1 Options data — roadmap phases 18–22

| Phase | Planned product | Data expected | TLAI future use |
|---|---|---|---|
| 18 | Option-chain snapshots | Expiry, strike, CE/PE bid/ask, spread, volume, OI, IV, Greeks, spot and timestamps | Options ML datasets, IV surface/context research, historical analogues |
| 19 | Contract shortlist | Liquidity, spread, expiry, delta filters, eligible contracts and rejection reasons | Study selection bias and contract suitability; reuse rejection reasons |
| 20 | Option premium patterns | Fixed-contract premium candles, pattern events, underlying confirmation, IV/time-decay context | Option setup research and premium-vs-underlying modelling |
| 21 | Risk/scenario calculator | Lot/quantity-aware premium risk and spot/IV/time scenarios, assumptions and units | Risk research and scenario labels; TradingAgents risk controls remain authoritative |
| 22 | OI/IV context | Strike concentrations, OI build-up/unwinding events, comparable-tenor IV history, estimated exposures | Options positioning/context research with clear heuristic/model labels |

**Dependencies and cautions:**
- A single option-chain snapshot is not a historical IV series.
- Comparable-tenor IV history requires recorded snapshots and consistent contract/tenor mapping.
- Supplied Greeks are model-derived and require unit, multiplier, freshness and sanity checks.
- Public OI does not reveal actual signed dealer exposure or participant ownership.
- Expired-options data is not automatically a continuous fixed-contract history.

### 4.2 Market breadth, participant and macro data — phases 23–27

| Phase | Planned product | Data expected | TLAI future use |
|---|---|---|---|
| 23 | Index heavyweight tracker | Official index constituents and effective-date weights; contribution and breadth | Index/sector context, point-in-time constituent-aware research |
| 24 | Participant tracker | Official FII/FPI, DII, CLIENT and PRO reports; cash/futures/options buckets | Daily positioning context and historical participant datasets |
| 25 | India/global news store | NSE/BSE announcements/results; RBI, SEBI, MoSPI/PIB, budget/policy; Indian business RSS where allowed; global central banks, US/China data, commodities, geopolitics; links and publication/retrieval times | Event knowledge graph, news-event studies, source-aware RAG |
| 26 | News scope resolver and sentiment | Instrument/sector/constituent-aware India/global topic resolution; entity-level sentiment, horizon, conflicts and source links | Event relevance and sentiment research; use same resolved evidence rather than another news collector |
| 27 | Cross-market and macro context | India VIX, GIFT, Nasdaq, crude, FX, yields; RBI policy, CPI, GDP, G-sec yields; FRED US macro | Regime features, cross-asset relationships and macro-event research |

**Participant-data guardrail:** Official reports are aggregate and typically end-of-day. CLIENT/PRO are exchange participant categories. These reports do not establish live strike-level ownership or actual executed signed buying/selling. Price/OI quadrants are heuristics, not proof of intent.

**News guardrail:** News must retain original URL, publication time, retrieval time, region, entities, sector/event tags and deduplication identity. Search snippets are discovery aids, not historical evidence. India and global sentiment remain separately labelled. Social data is lower weight and may not be point-in-time.

**Cross-market guardrail:** Delayed/stale status and verified coverage must be explicit. MCX crude is not interchangeable with Brent/WTI. No fixed directional relationship should be assumed between crude, VIX, global indices and NIFTY.

### 4.3 Agent-generated evidence and outcomes — phases 28–34

| Phase | Planned capability | Data products expected | TLAI future use |
|---|---|---|---|
| 28 | India analysts and tools | Technical, derivatives, pattern, options/OI, participant, cross-market, news and Indian macro reports; optional focus question | Agent reasoning research; opinions remain separate from measured facts |
| 29 | India config and portfolio/memory | Derivatives-aware portfolio context (lot, expiry, strike, option type), India benchmarks, settlement and decisions in Postgres | Context for prediction evaluation; never treat a recommendation as ground truth |
| 30 | Pattern scoreboard | Forward outcomes after pattern events at 5/15/60 minutes and 1 day, per instrument/timeframe, with sample sizes | High-value measured labels/outcomes if definitions, costs and data quality are retained |
| 31 | Setup reports | Evidence-based technical/futures/options/context reports with abstention when data insufficient | Source of research hypotheses and analyst-output evaluation |
| 32 | Monitor Agent | Event triage, deduplication, multi-timeframe confluence, cooldowns and daily LLM budget | Pattern lifecycle and alert triage outcomes |
| 33 | Expert panel | Independent technical/options/volatility-risk/news-macro views, skeptic, moderator and evidence references | Study disagreements and evidence use; do not turn panel votes into truth labels |
| 34 | Watchlist alerts | Scheduled scans, duplicate suppression, freshness and signal invalidation | Alert lifecycle and forward outcome evaluation |

### 4.4 API, replay, paper and web data — phases 35–38

| Phase | Planned capability | Data products expected | TLAI future use |
|---|---|---|---|
| 35 | Read-only API and WebSocket | Instruments, candles, patterns, option chain, reports, discussions, news/sentiment, analysis runs; live candle/event/alert updates | Preferred future integration boundary; use versioned contracts and auth |
| 36 | Historical replay and A/B | Reproducible point-in-time signals, costs/slippage assumptions, with/without derivatives and pattern context | Research/evaluation datasets and reproducibility checks |
| 37 | Paper tracking | Forward signals, hypothetical fills and measured outcomes, no live orders | Primary feedback source for outcome-based learning |
| 38 | Web app | Charts, patterns, option chain/OI, news/sentiment, discussions, reports, scoreboard and alerts | UI is not the integration source; consume underlying API/data contracts |

**Critical dependency:** TLAI should prioritize future consumption contracts for phases 35–37, but integration should wait until the owning team publishes stable schemas and freshness/retention guarantees.

---

## 5. Unified future data catalogue for TLAI

The following is the consolidated list of data products TLAI may eventually consume. It is a catalogue, not a statement that every feed exists now.

| Domain | Data product | Primary owner/source | Availability |
|---|---|---|---|
| Reference | Instruments, contracts, expiry, lot size, tick size | TradingAgents | Implemented |
| Reference | Exchange calendar and sessions | TradingAgents | Implemented for 2026; maintenance needed |
| Price | Historical OHLCV candles | TradingAgents/provider router | Built; Dhan live verification pending; Yahoo partial |
| Price | Live ticks/quotes/OI/previous close | TradingAgents/Dhan adapter | Built; live verification pending |
| Price | Recorded tick history and replay | TradingAgents recorder | Built locally; data exists only after successful recording |
| Derivatives | Option-chain quote/snapshot | TradingAgents/Dhan | Planned phase 18 |
| Derivatives | Option contract shortlist/rejection reasons | TradingAgents | Planned phase 19 |
| Derivatives | Option premium candles/pattern events | TradingAgents | Planned phase 20 |
| Derivatives | Option scenario/risk outputs | TradingAgents | Planned phase 21 |
| Derivatives | OI/IV history and strike context | TradingAgents | Planned phase 22 |
| Technical | Indicators, levels and support/resistance | TradingAgents | Implemented |
| Technical | Versioned spot/futures pattern events | TradingAgents | Implemented phases 15–16 |
| Futures | Basis, annualized basis, price/OI heuristic | TradingAgents | Implemented; live verification pending |
| Breadth | Index constituent weights and contribution | TradingAgents | Planned phase 23 |
| Participants | FII/FPI, DII, CLIENT, PRO official reports | TradingAgents | Planned phase 24 |
| News | Indian and global source-linked news | TradingAgents | Planned phase 25 |
| Sentiment | Instrument-aware entity sentiment and news scope | TradingAgents | Planned phase 26 |
| Macro | India and US macro releases/time series | TradingAgents | Planned phase 27; FRED US macro exists |
| Cross-market | India VIX, GIFT, Nasdaq, crude, FX, yields | TradingAgents | Planned phase 27; coverage to verify |
| Agent evidence | Analyst reports, debates, evidence references | TradingAgents | Existing graph; India-specific reports planned phase 28 |
| Outcomes | Pattern forward outcomes/scoreboard | TradingAgents | Planned phase 30 |
| Outcomes | Paper signals, hypothetical fills and exits | TradingAgents | Planned phase 37 |
| Operations | Freshness, gaps, provider health, recorder runs | TradingAgents | Some local components built; consolidated API exposure planned |
| Serving | Versioned REST/WebSocket data contracts | TradingAgents | Planned phase 35 |

---

## 6. What TLAI should build versus reuse

| Capability | TLAI decision | Reason |
|---|---|---|
| Dhan market-data connector | **Do not duplicate by default** | TradingAgents already owns the Dhan adapter and normalized market path |
| Another broker connector | **Gap-only** | First check provider coverage in TradingAgents |
| Instrument master | **Reuse** | Canonical IDs and contract metadata must stay consistent |
| Candle/tick/option-chain ingestion | **Reuse** | Avoid two feeds, rate-limit pressure and inconsistent histories |
| Exchange calendar | **Reuse** | One session truth for backtests and live processing |
| Indicators/levels/pattern detectors | **Reuse by default** | TradingAgents already calculates deterministic market features/events |
| Option analytics and risk/scenario outputs | **Consume when phases 18–22 arrive** | Avoid duplicate calculations and inconsistent assumptions |
| News collector and resolver | **Consume when phases 25–26 arrive** | One news scope/evidence set across TradingAgents consumers |
| Participant reports and index weights | **Consume when phases 23–24 arrive** | One official-source ingestion and effective-date history |
| Macro/cross-market context | **Consume when phase 27 arrives** | Avoid parallel collectors; add only documented missing series |
| Educational video/document ingestion | **Build in TLAI** | Unique TLAI responsibility |
| Knowledge extraction and educator profiles | **Build in TLAI** | Unique learning/knowledge responsibility |
| Knowledge graph and source-aware RAG | **Build in TLAI** | Unique TLAI intelligence foundation |
| Strategy hypothesis formalization | **Build in TLAI** | Learning/research responsibility; consume TA features/events |
| ML feature/label pipelines | **Build in TLAI, reuse source features** | TLAI owns ML lifecycle but must preserve upstream lineage |
| Model training/calibration/registry/inference | **Build in TLAI** | Unique predictive-intelligence responsibility |
| Strategy/model evaluation | **Build in TLAI, consume TA outcomes** | TLAI evaluates learning; TA owns paper execution/outcome source |
| Paper-trade engine | **Do not duplicate** | TradingAgents roadmap phase 37 owns paper tracking; no paper engine should be assumed before it is built |
| Learning from analyst opinions | **Build in TLAI with strict labels** | Opinions are qualitative evidence, not ground truth |
| TLAI-to-TA intelligence publication | **Build after contracts are agreed** | Future controlled exchange |

---

## 7. Data consumption contract requirements

TLAI should not read TradingAgents' PostgreSQL database directly or depend on its internal table names. The future preferred boundary is TradingAgents' published API/events/data exports, once phase 35 or another approved interface exists.

Every consumed data product should define:

- Stable product name and schema version.
- Canonical instrument/contract identifier and mapping version.
- Exchange, segment, timeframe and session where relevant.
- Event/exchange timestamp, receive/ingestion timestamp, publication timestamp where relevant, and `available_at`.
- Source/provider identity and upstream record/reference IDs.
- Data quality, missingness, stale/gap flags and validation status.
- Transformation/detector/rule version for derived products.
- As-of cutoff and point-in-time semantics.
- Licensing/usage/retention constraints.
- Update frequency, expected freshness and outage behaviour.
- Retention/history depth and correction/revision policy.
- Authentication, authorization, audit and idempotency rules.

TLAI may maintain its own immutable research snapshots or Parquet datasets for reproducibility, but these are derived copies with lineage, not a second authoritative market store.

### 7.1 Fallback rules

- Never silently switch from Dhan to Yahoo or another provider mid-series.
- Never mix sources without a source field and explicit normalization/adjustment policy.
- A fallback must be declared in the run manifest and research report.
- If freshness or completeness is inadequate, mark the product unavailable/stale and allow the consuming workflow to abstain.
- Do not fill missing ticks/candles with invented data.
- Historical datasets must retain the source and data revision used for each experiment.

## 8. Capability-gap process before TLAI implements any market-data module

Create a short gap record with:

1. Required data product and consuming use case.
2. TradingAgents module/API/data product that appears to provide it.
3. Evidence that the product is absent or insufficient.
4. Exact gap: instruments, fields, timeframe, history depth, latency/freshness, quality, licensing or availability.
5. Whether the issue can be solved by extending the existing TradingAgents owner module.
6. Proposed owner and provider.
7. Reuse contract and fallback policy.
8. Approval from the relevant repository owner/team.

Only after this review may a new TLAI-side connector or acquisition module be implemented.

## 9. Recommended integration sequence

1. **Now:** Keep TLAI standalone. Document expected TradingAgents products and ownership. No duplicate Dhan work.
2. **As TradingAgents phases 18–27 are developed:** Update this catalogue with actual schema, sample records, status and verification evidence. Do not assume future rows/fields until confirmed.
3. **As phases 28–34 are developed:** Identify which outputs are facts, deterministic events, agent opinions, alerts and measured outcomes; define separate contracts for each.
4. **When TradingAgents phase 35 or an approved interface exists:** Agree API/event schemas, authentication, freshness and history access. TLAI consumes only required data products.
5. **When phases 36–37 are available:** Connect reproducible replay and paper-outcome products to TLAI's evaluation/learning loop.
6. **After real integration tests:** Retire or disable any redundant TLAI-side market-data path that is no longer required, after confirming it has no separate approved purpose.

---

## 10. Open questions to resolve with the TradingAgents owner/team

These are not assumptions; they require confirmation from the separate team:

- Which phases 9–12 are currently running end-to-end on live Dhan data, and is tick/chain history actually accumulating?
- What exact schemas and retention policies exist for ticks, candles, option-chain snapshots, pattern events and outcomes?
- Does the local Postgres currently contain real Dhan data, Yahoo data, or only test/synthetic data for each table?
- Which provider is the source for each instrument/timeframe, and how are adjustments/corporate actions handled?
- Will phase 35 API expose historical queries, streaming subscriptions, bulk exports, or all three?
- What authentication and authorization model will the one-user API use?
- What are the actual update frequencies, rate limits and data freshness guarantees for each product?
- Will phase 37 paper tracking persist order lifecycle, hypothetical fill assumptions, brokerage, taxes, slippage, partial fills and expiry settlement?
- How will corrections, missing intervals, provider outages and recorder gaps be represented?
- Which raw data can be retained and shared with TLAI under provider/exchange licensing terms?

Until confirmed, TLAI should design against abstract contracts and not internal table names or guessed endpoints.

---

## 11. Final architecture rule

**TradingAgents discovers, ingests and maintains market/trading evidence. TLAI consumes that evidence, learns from educational sources, performs independent research and ML, validates findings, and publishes intelligence back to authorized consumers.**

The relationship is not “Dhan → two independent backends.” It is “approved providers → designated market-data owner (TradingAgents) → governed data products → TLAI learning/research,” with a future reverse path for validated TLAI intelligence.

This keeps one market-data truth, avoids duplicated provider costs and rate limits, preserves independent repositories, and allows TLAI to focus engineering effort on the intelligence that does not already exist.
