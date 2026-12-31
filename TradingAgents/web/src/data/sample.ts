// Fixed sample data for layout review (add ?demo=1 to the address) and for parts the API cannot serve yet (news).
import type { MarketPulseItemOut, MarketPulseOut } from '../api/types.ts'
import { toChartTime } from '../lib/chartTime.ts'
import type {
  Bar,
  Chart,
  DetailExtras,
  InstrumentRow,
  NewsItem,
  Overview,
  RunItem,
} from '../model.ts'

export const sampleNews: NewsItem[] = [
  { id: 'n1', title: 'Banks report stronger credit growth in the latest fortnight', sentiment: 'positive', source: 'Source A', time: '14:10' },
  { id: 'n2', title: 'Crude oil rises as supply concerns return', sentiment: 'negative', source: 'Source B', time: '13:42' },
  { id: 'n3', title: 'RBI policy meeting scheduled later this week', sentiment: 'neutral', source: 'Source C', time: '12:55' },
  { id: 'n4', title: 'FII flows turn net positive in index futures', sentiment: 'positive', source: 'Source A', time: '12:20' },
]

type Seed = [string, number, number, 'bullish' | 'bearish', string, number, number | null]

const ROWS: Seed[] = [
  ['NIFTY 50', 24812.3, 0.42, 'bullish', 'Breakout retest', 1.12, 3.1],
  ['BANKNIFTY', 53214.75, -0.31, 'bearish', 'Double top', 0.86, 1.8],
  ['FINNIFTY', 24105.6, 0.18, 'bullish', 'Higher low', 1.04, 0.9],
  ['MIDCPNIFTY', 12940.15, -0.12, 'bearish', 'Lower high', 0.92, -0.4],
  ['RELIANCE', 1452.8, 0.76, 'bullish', 'Cup and handle', 1.21, 4.6],
  ['HDFCBANK', 1018.45, -0.54, 'bearish', 'Trendline break', 0.78, 2.2],
  ['ICICIBANK', 1386.2, 0.33, 'bullish', 'Bull flag', 1.09, 1.4],
  ['INFY', 1624.9, -0.88, 'bearish', 'Head and shoulders', 0.81, 3.7],
  ['TCS', 3288.0, 0.21, 'bullish', 'Support retest', 1.02, 0.6],
  ['SBIN', 846.35, -0.47, 'bearish', 'Bearish engulfing', 0.88, 1.1],
]

const WALLS: Record<string, [number, number]> = {
  'NIFTY 50': [25000, 24500],
  BANKNIFTY: [53500, 53000],
  FINNIFTY: [24300, 24000],
  MIDCPNIFTY: [13100, 12800],
}

export const sampleOverview: Overview = {
  rows: ROWS.map(([symbol, ltp, changePct, direction, pattern, pcr, oiChangePct]): InstrumentRow => ({
    symbol,
    ltp,
    changePct,
    direction,
    pattern,
    pcr,
    oi: WALLS[symbol]
      ? { expiry: '2026-12-09', callWall: WALLS[symbol][0], putWall: WALLS[symbol][1], oiChangePct }
      : null,
  })),
  alerts: [
    { id: 'a1', title: 'NIFTY 50 breakout retest confirmed', detail: '24,780 retested at 14:21 on the 15m chart', tone: 'red' },
    { id: 'a2', title: 'BANKNIFTY PCR below 0.90', detail: 'Put writing is thinning near 53,000', tone: 'amber' },
    { id: 'a3', title: 'RELIANCE OI up 4.6%', detail: 'Long build-up with price above VWAP', tone: 'blue' },
    { id: 'a4', title: 'INFY head and shoulders forming', detail: 'Neckline at 1,610 on the daily chart', tone: 'amber' },
  ],
  news: sampleNews,
  sample: { rows: true, alerts: true, news: true },
}

type PulseSeed = { key: string; label: string; close: number; changePct: number; score: number; sign?: number; weight?: number }

const PULSE_SEEDS: PulseSeed[] = [
  { key: 'NIFTY', label: 'Nifty 50', close: 24812.3, changePct: 0.42, score: 3, weight: 3 },
  { key: 'sensex', label: 'Sensex', close: 81640.2, changePct: 0.38, score: 3, weight: 2 },
  { key: 'BANKNIFTY', label: 'Nifty Bank', close: 53214.75, changePct: -0.31, score: -2, weight: 2 },
  { key: 'nifty_fin_service', label: 'Nifty Financial Services', close: 24105.6, changePct: 0.18, score: 1, weight: 1 },
  { key: 'nifty_midcap50', label: 'Nifty Midcap 50', close: 16220.4, changePct: 0.64, score: 4, weight: 1 },
  { key: 'nifty_smallcap', label: 'Nifty Smallcap 250', close: 17480.9, changePct: -0.22, score: -1, weight: 1 },
  { key: 'india_vix', label: 'India VIX', close: 13.42, changePct: -3.1, score: -3, sign: -1, weight: 2 },
  { key: 'usd_inr', label: 'USD/INR', close: 84.71, changePct: 0.08, score: 1, sign: -1, weight: 1 },
  { key: 'crude_wti', label: 'Crude oil (WTI)', close: 71.36, changePct: 1.45, score: 3, sign: -1, weight: 1 },
  { key: 'bitcoin', label: 'Bitcoin', close: 96500, changePct: 2.1, score: 4 },
  { key: 'gold', label: 'Gold', close: 2652.3, changePct: 0.35, score: 1 },
  { key: 'silver', label: 'Silver', close: 31.12, changePct: -0.42, score: -1 },
  { key: 'ethereum', label: 'Ethereum', close: 3420.5, changePct: 1.6, score: 3 },
  { key: 'dow_jones', label: 'Dow Jones', close: 44210.6, changePct: 0.28, score: 1, weight: 0.5 },
  { key: 'sp500', label: 'S&P 500', close: 6050.2, changePct: 0.41, score: 2, weight: 0.5 },
  { key: 'nasdaq_composite', label: 'Nasdaq Composite', close: 19780.4, changePct: 0.72, score: 3, weight: 0.5 },
]

// Mirrors the backend's label thresholds (analysis/market_pulse.label_for); sample text only.
const pulseLabel = (score: number): string =>
  score <= -8 ? 'extremely bearish' : score <= -3 ? 'bearish' : score >= 8 ? 'extremely bullish' : score >= 3 ? 'bullish' : 'neutral'

function pulseItem({ key, label, close, changePct, score, sign = 1, weight = 0 }: PulseSeed): MarketPulseItemOut {
  const impact = score * sign
  return {
    key, category: 'sample', label, market: 'Sample', unit: '', status: 'current',
    direction: score > 0 ? 'bullish' : score < 0 ? 'bearish' : 'neutral',
    close, previous_close: close / (1 + changePct / 100), change_pct: changePct, last_date: '2026-12-03', lag_days: 0,
    source: 'sample', coverage_verified: false, caveat: 'Sample data for layout review.',
    score, score_label: pulseLabel(score), score_method: 'fixed_bands', z_score: null, typical_move_pct: null,
    move_points: score, pattern_points: 0, divergence_points: 0,
    impact_weight: weight, impact_sign: sign, impact_score: impact, impact_label: pulseLabel(impact),
    bullish_divergence: false, bearish_divergence: false,
    sparkline: Array.from({ length: 20 }, (_, i) => close * (1 + (changePct / 100) * (i / 19) + Math.sin(i * 1.7) * 0.002)),
  }
}

export const samplePulse: MarketPulseOut = {
  as_of: '2026-12-03T15:30:00+05:30',
  items: PULSE_SEEDS.map(pulseItem),
  derivatives: [
    { symbol: 'NIFTY', label: 'bullish', score: 3, confidence: 'medium', coverage_pct: 80, summary: 'Sample: put writing near 24,700.' },
    { symbol: 'BANKNIFTY', label: 'bearish', score: -2, confidence: 'low', coverage_pct: 70, summary: 'Sample: call writing near 53,500.' },
  ],
  caveat: 'Sample sentiment for layout review. Not live values.',
  rule_version: 'v2',
  overall_score: 1.9,
  overall_label: 'mildly bullish',
  coverage_pct: 86,
  used: PULSE_SEEDS.filter((seed) => seed.weight).map((seed) => seed.key),
  excluded: [],
}

const STEP_MINUTES: Record<string, number> = { '1m': 1, '5m': 5, '15m': 15, '60m': 60 }
const BARS = 90
const DAY_MS = 86_400_000
const IST_OFFSET_MS = 19_800_000
const SESSION_OPEN = 9 * 60 + 15
const SESSION_CLOSE = 15 * 60 + 30
const LAST_DAY = Date.UTC(2026, 11, 3) // Thursday 03 Dec 2026, the sample's latest session
const LAST_MINUTE = 14 * 60 + 30 // the sample's live bar starts at 14:30 IST

/** Bar start times in UTC ms, oldest first: weekday NSE sessions (09:15-15:30 IST) intraday, weekdays for daily. */
export function sampleTimes(timeframe: string): number[] {
  const times: number[] = []
  if (timeframe === '1w') {
    for (let i = 0; i < BARS; i += 1) times.push(LAST_DAY - 3 * DAY_MS - i * 7 * DAY_MS) // Mondays
    return times.reverse()
  }
  const step = timeframe === '1d' ? null : (STEP_MINUTES[timeframe] ?? 15)
  for (let day = LAST_DAY; times.length < BARS; day -= DAY_MS) {
    const weekday = new Date(day).getUTCDay()
    if (weekday === 0 || weekday === 6) continue
    if (step == null) {
      times.push(day)
      continue
    }
    const last = day === LAST_DAY ? LAST_MINUTE : SESSION_CLOSE - 1
    for (let minute = SESSION_OPEN + Math.floor((last - SESSION_OPEN) / step) * step; minute >= SESSION_OPEN && times.length < BARS; minute -= step) {
      times.push(day + minute * 60_000 - IST_OFFSET_MS)
    }
  }
  return times.reverse()
}

export function sampleChart(timeframe: string): Chart {
  const daily = timeframe === '1d' || timeframe === '1w'
  let seed = 7
  const random = () => {
    seed = (seed * 16807) % 2147483647
    return seed / 2147483647
  }
  const isoAt: string[] = []
  const bars: Bar[] = []
  let close = 24500
  const times = sampleTimes(timeframe)
  times.forEach((at, i) => {
    const iso = new Date(at).toISOString()
    const open = close
    close = open + (random() - 0.42) * 28
    const high = Math.max(open, close) + random() * 12
    const low = Math.min(open, close) - random() * 12
    isoAt.push(iso)
    bars.push({ time: toChartTime(iso, daily), open, high, low, close, volume: Math.round(800_000 + random() * 900_000), complete: i < times.length - 1 })
  })
  const shift = 24812.3 - bars[BARS - 1].close
  for (const b of bars) {
    b.open += shift
    b.high += shift
    b.low += shift
    b.close += shift
  }
  return {
    bars,
    support: 24683,
    resistance: 24894,
    patterns: [
      { name: 'Breakout retest', direction: 'bullish', detail: `${timeframe}, confirmed 14:21`, status: 'holding', at: isoAt[BARS - 9], price: 24780, invalidation: 24720 },
      { name: 'Bull flag', direction: 'bullish', detail: `${timeframe}, forming`, status: 'holding', at: isoAt[BARS - 20], price: 24650, invalidation: 24590 },
      { name: 'Higher low', direction: 'bullish', detail: `${timeframe}, confirmed yesterday`, status: 'holding', at: isoAt[BARS - 38], price: 24590, invalidation: 24540 },
    ],
    indicators: [],
  }
}

const CHAIN: [number, number, number, number, number, number, number][] = [
  [24600, 8.4, -2.1, 231.4, 14.2, 5.8, 38.6],
  [24650, 11.2, -1.4, 184.1, 21.9, 5.2, 33.1],
  [24700, 14.8, 0.6, 141.3, 34.6, 3.9, 29.7],
  [24750, 19.5, 1.8, 103.7, 52.4, 2.7, 24.3],
  [24800, 27.3, 3.4, 72.1, 77.8, 2.2, 27.9],
  [24850, 31.6, 4.1, 46.5, 110.2, 0.9, 18.2],
  [24900, 36.2, 3.7, 27.8, 148.9, -0.4, 14.6],
  [24950, 29.8, 7.5, 15.6, 192.3, -1.2, 10.1],
  [25000, 41.7, 2.9, 8.9, 240.5, -1.9, 8.4],
]

export const sampleExtras: DetailExtras = {
  ltp: 24812.3,
  changePct: 0.42,
  pcr: 1.12,
  oiChangePct: 3.1,
  basis: { label: 'Premium', points: 42 },
  chain: {
    expiry: '2026-12-09',
    capturedAt: '2026-12-03T14:32:00+05:30',
    spot: 24812.3,
    maxPain: 24850,
    rows: CHAIN.map(([strike, ceOi, ceChg, ceLtp, peLtp, peChg, peOi]) => ({
      strike,
      atm: strike === 24800,
      ceOi: ceOi * 1e5,
      ceOiChangePct: ceChg,
      ceLtp,
      peLtp,
      peOiChangePct: peChg,
      peOi: peOi * 1e5,
    })),
  },
  discussion: [
    { id: 'd1', who: 'Technical Analyst', direction: 'bullish', time: '14:24', text: 'Breakout above 24,780 was retested on lower volume and held. The 15m structure favours continuation while 24,720 holds.' },
    { id: 'd2', who: 'News Analyst', direction: 'neutral', time: '14:26', text: 'Headlines are mixed. Bank credit growth is supportive, while crude oil strength is a risk for the index.' },
    { id: 'd3', who: 'Bear Researcher', direction: 'bearish', time: '14:29', text: 'Call OI is building at 25,000 and 24,900, which can cap the move. Put writing at 24,700 is weaker than at the previous expiry.' },
    { id: 'd4', who: 'Risk Manager', direction: 'neutral', time: '14:32', text: 'Keep position size small until a close above resistance. The setup is invalid below the retest low.' },
  ],
  sample: { quote: true, derivatives: true, discussion: true },
}

const RUN_SEEDS: [string, 'bullish' | 'bearish' | 'neutral', string, string][] = [
  ['NIFTY 50', 'bullish', 'Buy', 'Breakout retest held above 24,780.'],
  ['BANKNIFTY', 'bearish', 'Sell', 'Double top with a falling PCR.'],
  ['FINNIFTY', 'bullish', 'Overweight', 'Higher low, OI supportive.'],
  ['MIDCPNIFTY', 'neutral', 'Hold', 'Mixed signals across agents.'],
  ['RELIANCE', 'bullish', 'Buy', 'Cup and handle with OI build-up.'],
  ['HDFCBANK', 'bearish', 'Underweight', 'Trendline break on the 1h chart.'],
  ['INFY', 'bearish', 'Sell', 'Head and shoulders, neckline at 1,610.'],
  ['TCS', 'neutral', 'Hold', 'Range-bound near support.'],
]

export const sampleRuns: RunItem[] = RUN_SEEDS.map(([symbol, direction, rating, decision], i) => ({
  id: 100 - i,
  symbol,
  status: 'succeeded',
  direction,
  rating,
  tradeDate: '2026-12-03',
  analysts: ['market', 'news', 'derivatives', 'pattern'],
  focus: '',
  createdAt: '2026-12-03T14:30:00+05:30',
  startedAt: '2026-12-03T14:30:02+05:30',
  finishedAt: '2026-12-03T14:31:10+05:30',
  decision: `${decision} This is analysis only and not an order.`,
  error: null,
}))

export const sampleReport = `# NIFTY 50 analysis, 03 Dec 2026

## Technical Analyst
Breakout above 24,780 was retested on lower volume and held. The 15m structure favours continuation while 24,720 holds.

## News Analyst
Headlines are mixed. Bank credit growth is supportive, while crude oil strength is a risk for the index.

## Bear Researcher
Call OI is building at 25,000 and 24,900, which can cap the move.

## Risk Manager
Keep position size small until a close above resistance. The setup is invalid below the retest low.

## Final decision
The bullish case holds while the retest low at 24,720 is intact. This is analysis only and not an order.`
