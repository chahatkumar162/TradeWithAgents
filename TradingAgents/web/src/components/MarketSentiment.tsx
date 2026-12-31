import { Link } from 'react-router'
import type { DerivativesPulseOut, MarketPulseItemOut, MarketPulseOut } from '../api/types.ts'
import { fmtDay, fmtPct, titleCase } from '../lib/format.ts'
import { ErrorNote, Note } from './ui.tsx'

interface CardSpec {
  title: string
  key: string
  derivatives?: string
}

const CARDS: CardSpec[] = [
  { title: 'NIFTY 50', key: 'NIFTY', derivatives: 'NIFTY' },
  { title: 'SENSEX', key: 'sensex' },
  { title: 'BANKNIFTY', key: 'BANKNIFTY', derivatives: 'BANKNIFTY' },
  { title: 'FINNIFTY', key: 'nifty_fin_service' },
  { title: 'MIDCAP 50', key: 'nifty_midcap50' },
  { title: 'SMALLCAP 250', key: 'nifty_smallcap' },
  { title: 'INDIA VIX', key: 'india_vix' },
  { title: 'USD / INR', key: 'usd_inr' },
  { title: 'CRUDE OIL', key: 'crude_wti' },
  { title: 'BITCOIN', key: 'bitcoin' },
  { title: 'GOLD', key: 'gold' },
  { title: 'SILVER', key: 'silver' },
  { title: 'ETHEREUM', key: 'ethereum' },
  { title: 'DOW', key: 'dow_jones' },
  { title: 'S&P 500', key: 'sp500' },
  { title: 'NASDAQ', key: 'nasdaq_composite' },
]

function Sparkline({ values }: { values: number[] }) {
  if (values.length < 2) {
    return <svg className="sentiment-spark sentiment-spark-placeholder" viewBox="0 0 100 28" role="img" aria-label="No trend data"><line x1="0" y1="14" x2="100" y2="14" /></svg>
  }
  const min = Math.min(...values)
  const max = Math.max(...values)
  const range = max - min || 1
  const points = values.map((value, index) => `${((index / (values.length - 1)) * 100).toFixed(1)},${(24 - ((value - min) / range) * 20).toFixed(1)}`).join(' ')
  return <svg className="sentiment-spark" viewBox="0 0 100 28" role="img" aria-label="Recent closes"><polyline points={points} /></svg>
}

function labelClass(label: string): string {
  return `label-${label.toLowerCase().replaceAll(' ', '-')}`
}

function explain(item: MarketPulseItemOut): string {
  const parts = [`Move ${fmtPct(item.change_pct)}`]
  if (item.z_score != null) parts.push(`${item.z_score.toFixed(1)}x its typical daily move (${item.typical_move_pct?.toFixed(2)}%)`)
  else if (item.change_pct != null) parts.push('fixed percent bands (not enough history for its own norm)')
  parts.push(`move ${item.move_points >= 0 ? '+' : ''}${item.move_points}`, `patterns ${item.pattern_points >= 0 ? '+' : ''}${item.pattern_points}`, `divergence ${item.divergence_points >= 0 ? '+' : ''}${item.divergence_points}`)
  if (item.impact_sign < 0) parts.push('shown as the effect on Indian equities: a rise is risk-off')
  return parts.join('; ')
}

function DerivativesLine({ derivative, symbol }: { derivative: DerivativesPulseOut | undefined; symbol: string }) {
  const text = derivative && derivative.score != null ? `${titleCase(derivative.label)} (${derivative.score > 0 ? '+' : ''}${derivative.score.toFixed(0)})` : 'Data unavailable'
  return (
    <Link className="sentiment-deriv" to={`/derivatives/${symbol}`} title={derivative?.summary}>
      Derivatives: <strong>{text}</strong>
    </Link>
  )
}

export function MarketSentiment({ pulse, error = null, onRetry }: { pulse: MarketPulseOut | null; error?: Error | null; onRetry?: () => void }) {
  const items = pulse?.items ?? []
  const anyStored = items.some((item) => item.status !== 'no_data')
  const score = pulse?.overall_score ?? 0
  const tone = score > 0 ? 'up' : score < 0 ? 'down' : 'flat'
  const noData = !pulse || pulse.used.length === 0
  return (
    <section className="sentiment-section">
      <div className="sentiment-head">
        <div>
          <h2>Market sentiment</h2>
          <p className="muted">Each market's latest daily move against its own typical move, with patterns and divergence, from -10 bearish to +10 bullish</p>
          {pulse && <p className="muted">{titleCase(pulse.overall_label)} overall, using {pulse.coverage_pct.toFixed(0)}% of the weighted inputs (rule {pulse.rule_version}). Stale or missing markets are left out, not counted as neutral.</p>}
        </div>
        <div className={`sentiment-score tone-${noData ? 'flat' : tone}`}>
          <strong>{noData ? '\u2014' : `${score > 0 ? '+' : ''}${score.toFixed(1)}`}</strong>
          <span>/ 10</span>
        </div>
      </div>
      <details className="sentiment-method">
        <summary>How this is calculated</summary>
        <ul>
          <li>Market score = move points + pattern points + divergence points, clipped to -10..+10.</li>
          <li>Move points: today's move divided by the market's typical daily move (RMS of the last 20 sessions, today excluded). Bands: 0.15x 0, 0.35x 1, 0.6x 2, 1x 3, 1.6x 5, 2.4x 7, beyond 10. Under 10 sessions of history the fixed percent bands are used.</li>
          <li>Pattern points: bullish minus bearish active patterns, capped at +/-2. Divergence: +/-2.</li>
          <li>Overall: weighted mean of each fresh market's effect on Indian equities. VIX, crude and USD/INR count with the sign flipped. Weights: Nifty 3, Bank Nifty 2, Sensex 2, India VIX 2, Nifty derivatives 2, Bank Nifty derivatives 1.5, others 0.5 to 1. Gold, silver, crypto and Brent are shown, not counted.</li>
        </ul>
        {pulse && pulse.excluded.length > 0 && <p className="muted">Left out of the overall: {pulse.excluded.join(', ')}.</p>}
      </details>
      {!pulse && (error ? <ErrorNote error={error} onRetry={onRetry} /> : <Note>Loading market sentiment...</Note>)}
      {pulse && !anyStored && <Note>No stored daily closes for these markets yet. Missing markets are not shown as neutral.</Note>}
      {pulse && anyStored && (
      <div className="sentiment-grid">
        {CARDS.map((card) => {
          const item = items.find((entry) => entry.key === card.key && entry.status !== 'no_data')
          const stale = item?.status === 'stale'
          const label = item ? item.impact_label.toUpperCase() : 'NO DATA'
          const derivative = card.derivatives ? pulse?.derivatives.find((entry) => entry.symbol === card.derivatives) : undefined
          return (
            <div key={card.key} className={`sentiment-card ${stale ? 'sentiment-stale' : ''}`}>
              <div className="sentiment-card-head">
                <strong>{card.title}</strong>
                <span className={`sentiment-label ${item ? labelClass(label) : 'label-neutral'}`} title={item ? explain(item) : undefined}>{stale ? 'STALE' : label}</span>
              </div>
              <div className="sentiment-move">
                {item ? <span className={item.change_pct != null && item.change_pct < 0 ? 'tone-down' : 'tone-up'}>{fmtPct(item.change_pct)}</span> : <span className="muted">Data unavailable</span>}
                {item?.last_date && <span className="muted"> {fmtDay(item.last_date)}</span>}
              </div>
              <Sparkline values={item?.sparkline ?? []} />
              {item ? (
                <div className="sentiment-scale sentiment-scale-signed" role="img" aria-label={`${card.title} sentiment ${item.impact_score > 0 ? '+' : ''}${item.impact_score}, on a scale from -10 bearish to +10 bullish`}>
                  <span className="sentiment-zero" />
                  <span className="sentiment-marker" style={{ left: `${((item.impact_score + 10) / 20) * 100}%` }} />
                </div>
              ) : (
                <div className="sentiment-scale sentiment-scale-signed sentiment-scale-empty" role="img" aria-label={`${card.title} sentiment: no data`} />
              )}
              <div className="sentiment-scale-labels"><span>-10 Bearish</span><span>0 Neutral</span><span>+10 Bullish</span></div>
              {item && item.impact_sign < 0 && <p className="sentiment-caption">A rise is risk-off for Indian equities</p>}
              {stale && item && <p className="sentiment-caption">Last close {item.lag_days} days ago; not in the overall</p>}
              {item && (item.bullish_divergence || item.bearish_divergence) && (
                <div className="divergence-badges">
                  {item.bullish_divergence && <span className="divergence-bullish">Bullish divergence</span>}
                  {item.bearish_divergence && <span className="divergence-bearish">Bearish divergence</span>}
                </div>
              )}
              {card.derivatives && <DerivativesLine derivative={derivative} symbol={card.derivatives} />}
            </div>
          )
        })}
      </div>
      )}
    </section>
  )
}
