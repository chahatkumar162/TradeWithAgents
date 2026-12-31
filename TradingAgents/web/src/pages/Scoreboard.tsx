import { useState } from 'react'
import { Card, DirectionTag, ErrorNote, Note, Segmented } from '../components/ui.tsx'
import { loadScoreboard, loadWatchlist } from '../data/real.ts'
import { useQuery } from '../hooks/useQuery.ts'
import { fmtPct } from '../lib/format.ts'
import { DEMO } from '../demo.ts'
import { SampleBadge } from '../components/ui.tsx'

const TIMEFRAMES = [
  { value: '15m', label: '15m' },
  { value: '60m', label: '1h' },
  { value: '1d', label: '1D' },
]

export function Scoreboard() {
  const watch = useQuery(() => {
    if (DEMO) return Promise.resolve([{ symbol: 'NIFTY 50', timeframes: ['15m', '60m', '1d'] }])
    return loadWatchlist()
  }, [])
  const [chosen, setChosen] = useState('')
  const [timeframe, setTimeframe] = useState('1d')
  const symbol = chosen || watch.data?.[0]?.symbol || ''
  const board = useQuery(() => {
    if (DEMO) {
      const rows = sampleRows(timeframe)
      return Promise.resolve({ events: 46, minSamples: 30, rows })
    }
    return symbol ? loadScoreboard(symbol, timeframe) : Promise.resolve(null)
  }, [symbol, timeframe])

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Scoreboard</h1>
          <p className="sub">How often stored pattern events held. Past hit rates are not a forecast.</p>
        </div>
        {DEMO && <SampleBadge />}
      </div>
      {watch.error && <ErrorNote error={watch.error} onRetry={watch.reload} />}
      <Card
        title="Pattern scoreboard"
        meta={
          <>
            <label className="select">
              <span className="sr-only">Instrument</span>
              <select value={symbol} onChange={(e) => setChosen(e.target.value)}>
                {(watch.data ?? []).map((w) => (
                  <option key={w.symbol} value={w.symbol}>
                    {w.symbol}
                  </option>
                ))}
              </select>
            </label>
            <Segmented label="Timeframe" options={TIMEFRAMES} value={timeframe} onChange={setTimeframe} />
          </>
        }
      >
        {board.error && <ErrorNote error={board.error} onRetry={board.reload} />}
        {!board.data && !board.error && <Note>{symbol ? 'Loading scoreboard...' : 'The watchlist is empty.'}</Note>}
        {board.data && board.data.rows.length === 0 && <Note>No stored pattern events for this instrument and timeframe.</Note>}
        {board.data && board.data.rows.length > 0 && (
          <>
            <div className="table-scroll">
              <table className="tbl">
                <thead>
                  <tr>
                    <th>Pattern</th>
                    <th>Direction</th>
                    <th>Horizon</th>
                    <th className="num">Events</th>
                    <th className="num">Scored</th>
                    <th className="num">Hits</th>
                    <th className="num" title="With its 95% Wilson interval: the range the true rate plausibly lies in, given the sample">Hit rate (95% range)</th>
                    <th className="num">Mean return</th>
                  </tr>
                </thead>
                <tbody>
                  {board.data.rows.map((r) => (
                    <tr key={`${r.pattern}-${r.direction}-${r.horizon}`}>
                      <td className="sym">{r.pattern}</td>
                      <td>
                        <DirectionTag direction={r.direction} />
                      </td>
                      <td>{r.horizon}</td>
                      <td className="num">{r.events}</td>
                      <td className="num">{r.scored}</td>
                      <td className="num">{r.hits}</td>
                      <td className="num">
                        {r.hitRate == null ? <span className="muted">Insufficient</span> : `${(r.hitRate * 100).toFixed(0)}%`}
                        {r.hitRate != null && r.hitRateLow != null && r.hitRateHigh != null && (
                          <span className="muted ci"> {(r.hitRateLow * 100).toFixed(0)}–{(r.hitRateHigh * 100).toFixed(0)}%</span>
                        )}
                      </td>
                      <td className="num">{fmtPct(r.meanReturnPct)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="chart-note">A hit rate shows after {board.data.minSamples} scored events. The range is a 95% Wilson interval: a wide range means the sample cannot tell the pattern from chance. Neutral patterns always show `Insufficient` for hit rate.</p>
          </>
        )}
      </Card>
    </>
  )
}

function sampleRows(timeframe: string) {
  const horizon = timeframe === '15m' ? '15m' : timeframe === '60m' ? '60m' : 'next session'
  // Sample rows; their intervals were computed with the backend's wilson_interval.
  return [
    { pattern: 'Breakout retest', direction: 'bullish' as const, horizon, events: 46, scored: 38, hits: 27, hitRate: 27 / 38, hitRateLow: 0.5524, hitRateHigh: 0.83, meanReturnPct: 0.82 },
    { pattern: 'Bull flag', direction: 'bullish' as const, horizon, events: 41, scored: 34, hits: 21, hitRate: 21 / 34, hitRateLow: 0.4504, hitRateHigh: 0.761, meanReturnPct: 0.51 },
    { pattern: 'Double top', direction: 'bearish' as const, horizon, events: 35, scored: 28, hits: 16, hitRate: null, hitRateLow: null, hitRateHigh: null, meanReturnPct: -0.33 },
    { pattern: 'Higher low', direction: 'bullish' as const, horizon, events: 33, scored: 31, hits: 18, hitRate: 18 / 31, hitRateLow: 0.4077, hitRateHigh: 0.7358, meanReturnPct: 0.27 },
    { pattern: 'Range', direction: 'neutral' as const, horizon, events: 29, scored: 24, hits: 0, hitRate: null, hitRateLow: null, hitRateHigh: null, meanReturnPct: 0.04 },
  ]
}
