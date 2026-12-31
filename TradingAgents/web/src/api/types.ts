// Only the fields the screens read; the full shapes are in the API's OpenAPI document.

export interface BarOut {
  start: string
  open: number
  high: number
  low: number
  close: number
  volume: number
  complete: boolean
}

export interface CandlesOut {
  total: number
  bars: BarOut[]
}

export interface IndicatorRowOut {
  start: string
  values: Record<string, { value: number; bars_used: number }>
}

export interface IndicatorsOut {
  rows: IndicatorRowOut[]
}

export interface LevelOut {
  price: number
  kind: 'high' | 'low'
}

export interface LevelsOut {
  last_close: number | null
  nearest_support: LevelOut | null
  nearest_resistance: LevelOut | null
}

export interface PatternEventOut {
  pattern: string
  direction: string
  anchor_start: string
  confirmed_at: string
  price: number
  invalidation_price: number
  status: 'holding' | 'failed'
  summary: string | null
}

export interface PatternEventsOut {
  events: PatternEventOut[]
}

export interface QuoteOut {
  ltp: number | null
  oi: number | null
  previous_oi: number | null
}

export interface ChainRowOut {
  strike: number
  ce: QuoteOut | null
  pe: QuoteOut | null
}

export interface OptionChainOut {
  expiry: string
  captured_at: string
  spot: number | null
  rows: ChainRowOut[]
}

export interface ContractMoveOut {
  oi_before: number | null
  oi_after: number | null
}

export interface OptionOiOut {
  expiry: string
  put_call_ratio: number | null
  calls: { top_strike: number | null }
  puts: { top_strike: number | null }
  build_up: { moves: ContractMoveOut[] } | null
}

export interface FuturesBasisOut {
  skipped: string | null
  bars: { basis: number; move: { oi_change_pct: number | null } | null }[]
}

export interface AlertScanWatchOut {
  symbol: string
  timeframe: string
  ok: boolean
  freshness: { state: 'fresh' | 'stale' | 'no_data' | 'no_session'; detail: string } | null
  raised: unknown[]
  invalidated: number
  withdrawn: number
  error: string | null
}

export interface AlertScanOut {
  scanned_at: string
  all_ok: boolean
  caveat: string
  results: AlertScanWatchOut[]
}

export interface ProviderRunOut {
  id: number
  provider: string
  dataset: string
  status: string
  rows_fetched: number
  rows_written: number
  error_code: string | null
  error_message: string | null
  finished_at: string | null
}

export interface JobStatusOut {
  provider: string
  dataset: string
  last_attempt_at: string
  last_status: string
  last_error_code: string | null
  last_success_at: string | null
}

export interface DataStatusOut {
  checked_at: string
  market_open: boolean | null
  state: 'live' | 'delayed' | 'no_data' | 'closed' | 'unknown'
  latest_capture_at: string | null
  age_seconds: number | null
  stale_after_seconds: number
  jobs: JobStatusOut[]
}

export interface MarketPulseItemOut {
  key: string
  category: string
  label: string
  market: string
  unit: string
  status: string
  direction: 'bullish' | 'bearish' | 'neutral'
  close: number | null
  previous_close: number | null
  change_pct: number | null
  last_date: string | null
  lag_days: number | null
  source: string | null
  coverage_verified: boolean
  caveat: string
  score: number
  score_label: string
  score_method: string
  z_score: number | null
  typical_move_pct: number | null
  move_points: number
  pattern_points: number
  divergence_points: number
  impact_weight: number
  impact_sign: number
  impact_score: number
  impact_label: string
  bullish_divergence: boolean
  bearish_divergence: boolean
  sparkline: number[]
}

export interface DerivativesPulseOut {
  symbol: string
  label: string
  score: number | null
  confidence: string
  coverage_pct: number
  summary: string
}

export interface MarketPulseOut {
  as_of: string
  items: MarketPulseItemOut[]
  derivatives: DerivativesPulseOut[]
  caveat: string
  rule_version: string
  overall_score: number
  overall_label: string
  coverage_pct: number
  used: string[]
  excluded: string[]
}

export interface AlertOut {
  symbol: string
  timeframe: string
  pattern: string
  direction: string
  confirmed_at: string
  summary: string
  status: string
}

export interface WatchOut {
  symbol: string
  timeframe: string
}

export interface WatchAddOut {
  instrument: { symbol: string; display_name: string }
  provider: string
  added: string[]
  already_watched: string[]
  note: string | null
}

export interface WatchRemoveOut {
  instrument: { symbol: string; display_name: string }
  provider: string
  removed: number
}

export interface RunOut {
  id: number
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled'
  symbol: string
  trade_date: string
  analysts: string[]
  focus: string
  created_at: string
  started_at: string | null
  finished_at: string | null
  rating: string | null
  decision: string | null
  error: string | null
}

export interface ScoreRowOut {
  pattern: string
  direction: string
  horizon: string
  events: number
  failed: number
  scored: number
  hits: number
  hit_rate: number | null
  mean_return_pct: number | null
  hit_rate_low?: number | null
  hit_rate_high?: number | null
}

export interface ScoreboardOut {
  min_samples: number
  events: number
  rows: ScoreRowOut[]
}

export type Freshness = 'live' | 'delayed' | 'eod' | 'stale' | 'unavailable'

export interface DataMetaOut {
  source: string | null
  as_of: string | null
  as_of_kind: string
  freshness: Freshness
  period: string | null
  note: string
}

export interface ExpiryInfoOut {
  expiry: string
  series: 'monthly' | 'weekly'
  days: number
  selected: boolean
}

export interface FnoInstrumentOut {
  symbol: string
  display_name: string
  kind: 'index' | 'stock'
  exchange_segment: string
  security_id: string
  lot_size: number | null
  expiry: string | null
  days_to_expiry: number | null
  expiries: ExpiryInfoOut[]
  listed_strikes: number
  listed_steps: number[]
}

export interface FnoSpotOut {
  available: boolean
  reason: string
  meta: DataMetaOut
  last_date: string | null
  open: number | null
  high: number | null
  low: number | null
  close: number | null
  previous_close: number | null
  change: number | null
  change_pct: number | null
  vwap: number | null
  vwap_reason: string
  z_score: number | null
  move_score: number | null
}

export interface FnoFuturesOut {
  available: boolean
  reason: string
  meta: DataMetaOut
  contract: string | null
  expiry: string | null
  close: number | null
  basis: number | null
  basis_pct: number | null
  annualised_pct: number | null
  zscore: number | null
  days_to_expiry: number | null
  price_change_pct: number | null
  oi: number | null
  oi_change: number | null
  oi_change_pct: number | null
  roll_share: number | null
  label: string | null
  next_contract: string | null
  basis_label: string | null
  basis_points: number | null
}

export interface ActivityOut {
  strike: number
  side: 'CE' | 'PE'
  ltp: number | null
  price_change_pct: number | null
  oi: number | null
  oi_change: number | null
  oi_change_pct: number | null
  oi_vs_typical: number | null
  volume: number | null
  bid: number | null
  ask: number | null
  bid_quantity: number | null
  ask_quantity: number | null
  spread_pct: number | null
  quote_quality: string[]
  state: string
  bias: 'bullish' | 'bearish' | 'neutral'
  strength: 'strong' | 'moderate' | 'weak' | 'none'
  oi_multiple: number | null
  flags: string[]
}

export interface StrikeRowOut {
  strike: number
  atm: boolean
  call: ActivityOut | null
  put: ActivityOut | null
  pcr: number | null
}

export interface WallOut {
  strike: number
  side: 'CE' | 'PE'
  role: 'support' | 'resistance'
  oi: number
  share_pct: number
  oi_change: number | null
  oi_change_pct: number | null
  strength: 'strong' | 'moderate' | 'weak'
  status: 'building' | 'weakening' | 'stable' | 'unknown'
  distance: number | null
  distance_pct: number | null
}

export interface OiLevelsOut {
  spot: number | null
  resistances: WallOut[]
  supports: WallOut[]
  nearest_resistance: WallOut | null
  nearest_support: WallOut | null
  strongest_resistance: WallOut | null
  strongest_support: WallOut | null
  broken_resistance: WallOut | null
  broken_support: WallOut | null
  position: number | null
  zone: string
  asymmetry: number | null
}

export interface FlowSummaryOut {
  ce_oi: number
  pe_oi: number
  ce_oi_change: number
  pe_oi_change: number
  pcr_change: number | null
  state_oi: Record<string, number>
  bullish_oi: number
  bearish_oi: number
  bias_score: number | null
  significant: number
  contracts: number
  top_additions: ActivityOut[]
  top_reductions: ActivityOut[]
  total_oi_change_pct: number | null
}

export interface IvContextOut {
  status: string
  days_to_expiry: number
  current_iv: number | null
  samples: number
  sample_days: number
  percentile: number | null
  reason: string
}

export interface FnoChainOut {
  available: boolean
  reason: string
  meta: DataMetaOut
  expiry: string | null
  captured_at: string | null
  reference: number | null
  reference_kind: string | null
  atm: number | null
  step: number | null
  steps_seen: number[]
  expected_move: number | null
  expected_low: number | null
  expected_high: number | null
  atm_iv: number | null
  iv_context: IvContextOut | null
  window_low: number | null
  window_high: number | null
  window_method: string | null
  totals: FlowSummaryOut | null
  pcr: { total: number | null; window: number | null; volume: number | null; reading: string; crowded: boolean } | null
  max_pain: { strike: number; distance_pct: number | null; curve: [number, number][] } | null
  straddle: { strike: number; premium: number; pct_of_reference: number | null } | null
  skew: { method: string; put_strike: number; call_strike: number; put_iv: number; call_iv: number; skew: number; ratio: number | null; reading: string } | null
  smile: { strike: number; call_iv: number | null; put_iv: number | null }[]
  levels: OiLevelsOut | null
  strikes: StrikeRowOut[]
  flagged_contracts: number
  notional_note: string
}

export interface MonitorChangeOut {
  minutes: number
  status: 'ok' | 'no_reference'
  before_at: string | null
  after_at: string | null
  actual_minutes: number | null
  spot_change_pct: number | null
  ce_oi_change: number | null
  pe_oi_change: number | null
  pcr_before: number | null
  pcr_after: number | null
  atm_iv_change: number | null
  support_before: number | null
  support_after: number | null
  resistance_before: number | null
  resistance_after: number | null
  bias_score: number | null
  additions: ActivityOut[]
  reductions: ActivityOut[]
  facts: string[]
}

export interface BucketLineOut {
  bucket: string
  long: number
  short: number
  net: number
  net_pct: number | null
  stance: string
  d_long: number | null
  d_short: number | null
  d_net: number | null
  d_net_pct: number | null
  action: string | null
}

export interface ParticipantCategoryOut {
  category: 'FII' | 'DII' | 'Pro' | 'Client'
  future: BucketLineOut
  call: BucketLineOut
  put: BucketLineOut
  option_stance: number | null
  cash: { category: string; buy_value_cr: number; sell_value_cr: number; net_value_cr: number } | null
}

export interface FnoParticipantsOut {
  available: boolean
  reason: string
  meta: DataMetaOut
  cash_meta: DataMetaOut
  view: {
    trade_date: string
    previous_date: string | null
    scope: 'index' | 'stock'
    categories: ParticipantCategoryOut[]
    divergences: { kind: string; text: string }[]
    fii_score: number | null
    fii_parts: Record<string, number>
  } | null
  scope_note: string
}

export interface FnoVolatilityOut {
  available: boolean
  reason: string
  meta: DataMetaOut
  vix: number | null
  vix_change_pct: number | null
  vix_z: number | null
  vix_date: string | null
}

export interface VerdictComponentOut {
  key: string
  label: string
  weight: number
  score: number | null
  freshness: Freshness
  contribution: number | null
  detail: string
}

export interface FnoVerdictOut {
  score: number | null
  label: string
  bias: 'bullish' | 'bearish' | 'neutral' | 'conflicting' | 'unavailable'
  confidence: 'high' | 'medium' | 'low' | 'none'
  confidence_value: number
  coverage_pct: number
  components: VerdictComponentOut[]
  bullish_drivers: VerdictComponentOut[]
  bearish_drivers: VerdictComponentOut[]
  conflicts: string[]
  watch: string[]
  summary: string
}

export interface HealthRowOut {
  name: string
  freshness: Freshness
  source: string | null
  as_of: string | null
  note: string
}

export interface FnoAnalysisOut {
  as_of: string
  instrument: FnoInstrumentOut
  spot: FnoSpotOut
  futures: FnoFuturesOut
  chain: FnoChainOut
  monitor: { available: boolean; reason: string; meta: DataMetaOut; windows: MonitorChangeOut[] }
  participants: FnoParticipantsOut
  volatility: FnoVolatilityOut
  verdict: FnoVerdictOut
  health: HealthRowOut[]
  rule_versions: Record<string, string>
  caveat: string
}

export interface FnoUnderlyingOut {
  symbol: string
  kind: 'index' | 'stock'
  nearest_expiry: string
  lot_size: number
}
