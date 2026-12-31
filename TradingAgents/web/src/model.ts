// View models: what the screens draw. data/real.ts builds them from the API, data/sample.ts from fixed samples.

export type Direction = 'bullish' | 'bearish' | 'neutral'
export type Tone = 'red' | 'amber' | 'blue' | 'green'

export interface OiSummary {
  expiry: string
  callWall: number | null
  putWall: number | null
  oiChangePct: number | null
}

export interface InstrumentRow {
  symbol: string
  ltp: number | null
  changePct: number | null
  direction: Direction | null
  pattern: string | null
  pcr: number | null
  oi: OiSummary | null
}

export interface AlertItem {
  id: string
  title: string
  detail: string
  tone: Tone
}

export interface NewsItem {
  id: string
  title: string
  sentiment: 'positive' | 'negative' | 'neutral'
  source: string
  time: string
}

export interface Overview {
  rows: InstrumentRow[]
  alerts: AlertItem[]
  news: NewsItem[]
  /** Which parts are sample data, so the screen can say so. */
  sample: { rows: boolean; alerts: boolean; news: boolean }
}

export interface Bar {
  time: string | number
  open: number
  high: number
  low: number
  close: number
  volume: number
  complete: boolean
}

export interface PatternItem {
  name: string
  direction: Direction
  detail: string
  status: 'holding' | 'failed'
  /** Bar time the event is drawn on. */
  at: string
  price: number
  invalidation: number
}

export interface ChartIndicatorPoint {
  time: string | number
  ema20: number | null
  ema50: number | null
  ema200: number | null
  rsi14: number | null
  atr14: number | null
  vwap: number | null
}

export interface Chart {
  bars: Bar[]
  support: number | null
  resistance: number | null
  patterns: PatternItem[]
  indicators: ChartIndicatorPoint[]
}

export interface ChainLine {
  strike: number
  atm: boolean
  ceOi: number | null
  ceOiChangePct: number | null
  ceLtp: number | null
  peLtp: number | null
  peOiChangePct: number | null
  peOi: number | null
}

export interface ChainView {
  expiry: string
  capturedAt: string
  spot: number | null
  /** The strike where option buyers lose most at expiry, from the backend. */
  maxPain: number | null
  rows: ChainLine[]
}

export interface DiscussionItem {
  id: string
  who: string
  direction: Direction
  time: string
  text: string
}

export interface DetailExtras {
  ltp: number | null
  changePct: number | null
  pcr: number | null
  oiChangePct: number | null
  basis: { label: string; points: number } | null
  chain: ChainView | null
  discussion: DiscussionItem[]
  sample: { quote: boolean; derivatives: boolean; discussion: boolean }
}

export interface RunItem {
  id: number
  symbol: string
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled'
  direction: Direction | null
  rating: string | null
  tradeDate: string
  analysts: string[]
  focus: string
  createdAt: string
  startedAt: string | null
  finishedAt: string | null
  decision: string | null
  error: string | null
}

export interface ScoreLine {
  pattern: string
  direction: Direction
  horizon: string
  events: number
  scored: number
  hits: number
  hitRate: number | null
  /** 95% Wilson interval around hitRate, from the backend. */
  hitRateLow: number | null
  hitRateHigh: number | null
  meanReturnPct: number | null
}
