import { del, get, getText, post, sym } from '../api/client.ts'
import type {
  AlertOut,
  AlertScanOut,
  CandlesOut,
  FnoAnalysisOut,
  IndicatorsOut,
  LevelsOut,
  PatternEventsOut,
  RunOut,
  ScoreboardOut,
  WatchOut,
  WatchAddOut,
  WatchRemoveOut,
} from '../api/types.ts'
import { toChartTime } from '../lib/chartTime.ts'
import { fmtWhen, istDay, ratingDirection, titleCase, toDirection } from '../lib/format.ts'
import type {
  AlertItem,
  Chart,
  DetailExtras,
  InstrumentRow,
  Overview,
  RunItem,
  ScoreLine,
} from '../model.ts'

const LOOKBACK_DAYS: Record<string, number> = { '1m': 3, '5m': 7, '15m': 25, '60m': 90, '1d': 400, '1w': 1800 }
const MAX_BARS = 300

const ok = <T>(result: PromiseSettledResult<T>): T | null => (result.status === 'fulfilled' ? result.value : null)

export const addWatchlist = (symbol: string, timeframes: string[], segment?: string): Promise<WatchAddOut> =>
  post<WatchAddOut>('/watchlist', { symbol, timeframes, provider: 'dhan', segment })

export const removeWatchlist = (symbol: string): Promise<WatchRemoveOut> =>
  del<WatchRemoveOut>(`/watchlist/${sym(symbol)}`, { provider: 'dhan' })

export async function loadWatchlist(): Promise<{ symbol: string; timeframes: string[] }[]> {
  const { items } = await get<{ items: WatchOut[] }>('/watchlist')
  const canonical = (label: string): string => {
    const map: Record<string, string> = {
      'Nifty 50': 'NIFTY',
      'Nifty Bank': 'BANKNIFTY',
      Finnifty: 'FINNIFTY',
      'Nifty Midcap Select': 'MIDCPNIFTY',
      'HDFC Bank': 'HDFCBANK',
      'Reliance Industries': 'RELIANCE',
      'Tata Consultancy Services': 'TCS',
    }
    return map[label] ?? label
  }
  const bySymbol = new Map<string, string[]>()
  for (const item of items) {
    const symbol = canonical(item.symbol)
    bySymbol.set(symbol, [...(bySymbol.get(symbol) ?? []), item.timeframe])
  }
  return [...bySymbol].map(([symbol, timeframes]) => ({ symbol, timeframes }))
}

function alertItem(alert: AlertOut): AlertItem {
  const direction = toDirection(alert.direction)
  return {
    id: `${alert.symbol}-${alert.timeframe}-${alert.pattern}-${alert.confirmed_at}`,
    title: `${alert.symbol} ${titleCase(alert.pattern)}`,
    detail: alert.summary || `${alert.timeframe}, confirmed ${fmtWhen(alert.confirmed_at)}`,
    tone: direction === 'bullish' ? 'green' : direction === 'bearish' ? 'red' : 'blue',
  }
}

export async function loadOverview(): Promise<Overview> {
  const data = await get<{
    rows: InstrumentRow[]
    alerts: AlertItem[]
  }>('/dashboard/overview')
  // Headlines are not served to the dashboard yet; live mode shows none rather than sample text.
  return {
    rows: data.rows,
    alerts: data.alerts,
    news: [],
    sample: { rows: false, alerts: false, news: false },
  }
}
export const scanAlerts = (): Promise<AlertScanOut> => post<AlertScanOut>('/alert-scans')

export async function loadAlerts(status: string): Promise<AlertItem[]> {
  const { items } = await get<{ items: AlertOut[] }>('/alerts', { status, limit: 100 })
  return items.map(alertItem)
}

export async function loadChart(symbol: string, timeframe: string): Promise<Chart> {
  const path = `/instruments/${sym(symbol)}`
  const daily = timeframe === '1d' || timeframe === '1w'
  const start = istDay(new Date(), -(LOOKBACK_DAYS[timeframe] ?? 30))
  const [candles, levels, events, indicators] = await Promise.allSettled([
    get<CandlesOut>(`${path}/candles`, { start, timeframe, limit: MAX_BARS, partial: true, provider: 'yfinance' }),
    get<LevelsOut>(`${path}/levels`, { timeframe, window: 3, limit: 1, provider: 'yfinance' }),
    get<PatternEventsOut>(`${path}/patterns`, { timeframe, limit: 20, provider: 'yfinance' }),
    get<IndicatorsOut>(`${path}/indicators`, { timeframe, limit: MAX_BARS, provider: 'yfinance' }),
  ])
  if (candles.status === 'rejected') throw candles.reason
  const found = ok(levels)
  return {
    bars: candles.value.bars.map((b) => ({
      time: toChartTime(b.start, daily),
      open: b.open,
      high: b.high,
      low: b.low,
      close: b.close,
      volume: b.volume,
      complete: b.complete,
    })),
    support: found?.nearest_support?.price ?? null,
    resistance: found?.nearest_resistance?.price ?? null,
    patterns: (ok(events)?.events ?? []).map((e) => ({
      name: titleCase(e.pattern),
      direction: toDirection(e.direction),
      detail: `${timeframe}, confirmed ${fmtWhen(e.confirmed_at)}`,
      status: e.status,
      at: e.confirmed_at,
      price: e.price,
      invalidation: e.invalidation_price,
    })),
    indicators: (ok(indicators)?.rows ?? []).map((row) => ({
      time: toChartTime(row.start, daily),
      ema20: row.values.ema_20?.value ?? null,
      ema50: row.values.ema_50?.value ?? null,
      ema200: row.values.ema_200?.value ?? null,
      rsi14: row.values.rsi_14?.value ?? null,
      atr14: row.values.atr_14?.value ?? null,
      vwap: row.values.vwap?.value ?? null,
    })),
  }
}

export async function loadExtras(symbol: string): Promise<DetailExtras> {
  const [analysis, runs] = await Promise.allSettled([
    get<FnoAnalysisOut>(`/instruments/${sym(symbol)}/fno-analysis`),
    get<{ items: RunOut[] }>('/analysis-runs', { status: 'succeeded', limit: 50 }),
  ])
  const view = ok(analysis)
  if (!view) return { ltp: null, changePct: null, pcr: null, oiChangePct: null, basis: null, chain: null, discussion: [], sample: { quote: false, derivatives: false, discussion: false } }
  const run = ok(runs)?.items.find((r) => r.symbol.toUpperCase() === symbol.toUpperCase() && r.decision)
  return {
    ltp: view.spot.close,
    changePct: view.spot.change_pct,
    pcr: view.chain.pcr?.total ?? null,
    oiChangePct: view.chain.totals?.total_oi_change_pct ?? null,
    basis: view.futures.available ? { label: view.futures.basis_label ?? 'Unavailable', points: view.futures.basis_points ?? 0 } : null,
    chain: view.chain.available && view.chain.expiry && view.chain.captured_at ? {
      expiry: view.chain.expiry,
      capturedAt: view.chain.captured_at,
      spot: view.chain.reference,
      maxPain: view.chain.max_pain?.strike ?? null,
      rows: view.chain.strikes.map((r) => ({
        strike: r.strike,
        atm: r.atm,
        ceOi: r.call?.oi ?? null,
        ceOiChangePct: r.call?.oi_change_pct ?? null,
        ceLtp: r.call?.ltp ?? null,
        peLtp: r.put?.ltp ?? null,
        peOiChangePct: r.put?.oi_change_pct ?? null,
        peOi: r.put?.oi ?? null,
      })),
    } : null,
    discussion: run ? [{ id: `run-${run.id}`, who: 'Final decision', direction: ratingDirection(run.rating) ?? 'neutral', time: fmtWhen(run.finished_at ?? run.created_at), text: run.decision ?? '' }] : [],
    sample: { quote: false, derivatives: false, discussion: false },
  }
}
export async function loadRuns(): Promise<RunItem[]> {
  const { items } = await get<{ items: RunOut[] }>('/analysis-runs', { limit: 50 })
  return items.map((r) => ({
    id: r.id,
    symbol: r.symbol,
    status: r.status,
    direction: ratingDirection(r.rating),
    rating: r.rating,
    tradeDate: r.trade_date,
    analysts: r.analysts,
    focus: r.focus,
    createdAt: r.created_at,
    startedAt: r.started_at,
    finishedAt: r.finished_at,
    decision: r.decision,
    error: r.error,
  }))
}

export const loadReport = (id: number): Promise<string> => getText(`/analysis-runs/${id}/report`)

export async function loadScoreboard(symbol: string, timeframe: string): Promise<{ events: number; minSamples: number; rows: ScoreLine[] }> {
  const board = await get<ScoreboardOut>(`/instruments/${sym(symbol)}/pattern-scoreboard`, { timeframe })
  return {
    events: board.events,
    minSamples: board.min_samples,
    rows: board.rows.map((r) => ({
      pattern: titleCase(r.pattern),
      direction: toDirection(r.direction),
      horizon: r.horizon,
      events: r.events,
      scored: r.scored,
      hits: r.hits,
      hitRate: r.hit_rate,
      hitRateLow: r.hit_rate_low ?? null,
      hitRateHigh: r.hit_rate_high ?? null,
      meanReturnPct: r.mean_return_pct,
    })),
  }
}
