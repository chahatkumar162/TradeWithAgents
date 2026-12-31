import { useState, type CSSProperties, type ReactNode } from 'react'
import type {
  FnoAnalysisOut,
  FnoChainOut,
  FnoVolatilityOut,
  OiLevelsOut,
  StrikeRowOut,
  WallOut,
} from '../api/types.ts'
import { Card, Change, Note, ScrollArea, Segmented, Trend } from '../components/ui.tsx'
import { dash, fmtOi, fmtOiSigned, fmtPct, fmtPrice, fmtRatio, fmtSigned, fmtStrike, fmtWhen, tone } from '../lib/format.ts'
import { FUTURES_LABEL, STATE_TEXT, STRENGTH_DOTS } from './labels.ts'
import { BiasTag, FreshnessChip, Unavailable } from './shared.tsx'

function Line({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <div title={hint}>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  )
}

export function Snapshot({ data }: { data: FnoAnalysisOut }) {
  const { spot, futures, chain, instrument } = data
  return (
    <div className="fno-kpis">
      <Card title="Spot" meta={<FreshnessChip meta={spot.meta} />}>
        {spot.available ? (
          <dl className="fno-dl">
            <Line label="Close">{fmtPrice(spot.close)}</Line>
            <Line label="Change"><span className={`tone-${tone(spot.change)}`}>{fmtSigned(spot.change)} ({fmtPct(spot.change_pct)})</span></Line>
            <Line label="Day high / low">{fmtPrice(spot.high)} / {fmtPrice(spot.low)}</Line>
            <Line label="Previous close">{fmtPrice(spot.previous_close)}</Line>
            <Line label="VWAP" hint={spot.vwap_reason}>{spot.vwap == null ? 'Data unavailable' : fmtPrice(spot.vwap)}</Line>
            <Line label="Session">{spot.last_date ?? dash}</Line>
          </dl>
        ) : (
          <Unavailable reason={spot.reason} />
        )}
      </Card>
      <Card title="Futures" meta={<FreshnessChip meta={futures.meta} />}>
        {futures.available ? (
          <dl className="fno-dl">
            <Line label="Contract">{futures.contract}</Line>
            <Line label="Close">{fmtPrice(futures.close)}</Line>
            <Line label="Basis" hint="Future close minus spot close of the same bar">{fmtSigned(futures.basis)} ({fmtPct(futures.basis_pct)})</Line>
            <Line label="Annualised">{fmtPct(futures.annualised_pct)}</Line>
            <Line label="OI">{fmtOi(futures.oi)} ({fmtOiSigned(futures.oi_change)}, {fmtPct(futures.oi_change_pct)})</Line>
            <Line label="Price + OI reading">{futures.label ? FUTURES_LABEL[futures.label] ?? futures.label : dash}</Line>
          </dl>
        ) : (
          <Unavailable reason={futures.reason} />
        )}
      </Card>
      <Card title="Option-implied range" meta={<FreshnessChip meta={chain.meta} />}>
        {chain.available ? (
          <dl className="fno-dl">
            <Line label="ATM strike">{fmtStrike(chain.atm)} <span className="muted">(step {chain.step ?? dash})</span></Line>
            <Line label="Expected move" hint="Spot x ATM IV x sqrt(days to expiry / 365)">{chain.expected_move == null ? 'Data unavailable' : `\u00B1${fmtStrike(chain.expected_move)}`}</Line>
            <Line label="Implied range">{chain.expected_low == null ? dash : `${fmtStrike(chain.expected_low)} to ${fmtStrike(chain.expected_high)}`}</Line>
            <Line label="ATM straddle">{chain.straddle ? `${fmtPrice(chain.straddle.premium)} (${fmtPct(chain.straddle.pct_of_reference, false)})` : 'Data unavailable'}</Line>
            <Line label="ATM IV">{chain.atm_iv == null ? dash : `${chain.atm_iv.toFixed(1)}`} {chain.iv_context?.percentile != null ? <span className="muted">P{chain.iv_context.percentile.toFixed(0)}</span> : <span className="muted" title={chain.iv_context?.reason}>no percentile yet</span>}</Line>
            <Line label="Days / lot">{instrument.days_to_expiry ?? dash} d / {instrument.lot_size ?? dash}</Line>
          </dl>
        ) : (
          <Unavailable reason={chain.reason} />
        )}
      </Card>
      <Card title="PCR and max pain" meta={<FreshnessChip meta={chain.meta} />}>
        {chain.available && chain.pcr ? (
          <dl className="fno-dl">
            <Line label="PCR (OI)" hint="Total put OI / total call OI">{fmtRatio(chain.pcr.total)} <span className="muted">{chain.pcr.reading}{chain.pcr.crowded ? ', crowded' : ''}</span></Line>
            <Line label="PCR (window)">{fmtRatio(chain.pcr.window)}</Line>
            <Line label="PCR (volume)">{fmtRatio(chain.pcr.volume)}</Line>
            <Line label="Put/call OI-change ratio" hint="Put OI change / call OI change, only when both rose. Not the PCR.">{chain.totals?.pcr_change == null ? 'Data unavailable' : fmtRatio(chain.totals.pcr_change)}</Line>
            <Line label="Max pain" hint="Strike where option buyers lose most at expiry">{chain.max_pain ? `${fmtStrike(chain.max_pain.strike)} (${fmtPct(chain.max_pain.distance_pct)})` : 'Data unavailable'}</Line>
            <Line label="Total OI">{fmtOi(chain.totals?.ce_oi)} CE / {fmtOi(chain.totals?.pe_oi)} PE</Line>
          </dl>
        ) : (
          <Unavailable reason={chain.reason} />
        )}
      </Card>
    </div>
  )
}

function wallText(wall: WallOut | null): string {
  if (!wall) return 'None'
  return `${fmtStrike(wall.strike)} \u00B7 ${wall.strength} \u00B7 ${wall.status}`
}

export function LevelsPanel({ chain }: { chain: FnoChainOut }) {
  const levels: OiLevelsOut | null = chain.levels
  if (!chain.available || !levels) {
    return <Card title="Support and resistance from open interest" meta={<FreshnessChip meta={chain.meta} />}><Unavailable reason={chain.reason} /></Card>
  }
  const marks = [
    chain.expected_low, chain.expected_high, levels.spot, levels.nearest_support?.strike, levels.nearest_resistance?.strike,
    levels.strongest_support?.strike, levels.strongest_resistance?.strike, chain.max_pain?.strike,
  ].filter((v): v is number => v != null)
  const low = Math.min(...marks)
  const high = Math.max(...marks)
  const pad = (high - low) * 0.06 || 1
  const x = (value: number) => `${((value - (low - pad)) / (high - low + 2 * pad)) * 100}%`
  const marker = (value: number | null | undefined, className: string, label: string, row: 0 | 1 | 2) => value == null ? null : (
    <span className={`fno-mark ${className} row-${row}`} style={{ left: x(value) }}><i />{label} {fmtStrike(value)}</span>
  )
  return (
    <Card title="Support and resistance from open interest" meta={<FreshnessChip meta={chain.meta} />}>
      <div className="fno-range" role="img" aria-label="Spot against the OI walls and the option-implied range">
        {chain.expected_low != null && chain.expected_high != null && (
          <span className="fno-band" style={{ left: x(chain.expected_low), width: `calc(${x(chain.expected_high)} - ${x(chain.expected_low)})` }} title="Option-implied range" />
        )}
        <span className="fno-track" />
        {marker(levels.nearest_support?.strike, 'support', 'Support', 0)}
        {marker(levels.nearest_resistance?.strike, 'resistance', 'Resistance', 0)}
        {marker(levels.spot, 'spot', 'Spot', 1)}
        {marker(chain.max_pain?.strike, 'pain', 'Max pain', 2)}
      </div>
      <p className="fno-range-note">
        Shaded band is the option-implied range{chain.expected_low != null ? ` (${fmtStrike(chain.expected_low)} to ${fmtStrike(chain.expected_high)})` : ' (needs an ATM IV)'}.
        {levels.position != null && ` Spot is ${(levels.position * 100).toFixed(0)}% of the way from support to resistance (${levels.zone.replaceAll('_', ' ')}).`}
      </p>
      <div className="fno-levels-grid">
        <div>
          <h3>Resistance (call OI above spot)</h3>
          <dl className="fno-dl">
            <Line label="Nearest">{wallText(levels.nearest_resistance)}</Line>
            <Line label="Strongest">{wallText(levels.strongest_resistance)}</Line>
            {levels.broken_resistance && <Line label="Call wall below spot">{wallText(levels.broken_resistance)}</Line>}
          </dl>
        </div>
        <div>
          <h3>Support (put OI below spot)</h3>
          <dl className="fno-dl">
            <Line label="Nearest">{wallText(levels.nearest_support)}</Line>
            <Line label="Strongest">{wallText(levels.strongest_support)}</Line>
            {levels.broken_support && <Line label="Put wall above spot">{wallText(levels.broken_support)}</Line>}
          </dl>
        </div>
        <div>
          <h3>Balance</h3>
          <dl className="fno-dl">
            <Line label="Wall asymmetry" hint="(support OI - resistance OI) / sum; positive when the put wall is heavier">{levels.asymmetry == null ? 'Data unavailable' : fmtSigned(levels.asymmetry)}</Line>
            <Line label="Walls shown">{levels.supports.length} support, {levels.resistances.length} resistance</Line>
          </dl>
        </div>
      </div>
    </Card>
  )
}

function OiCell({ value, max, side }: { value: number | null; max: number; side: 'ce' | 'pe' }) {
  const width = value != null && max > 0 ? Math.min(100, (value / max) * 100) : 0
  return (
    <td className={`num fno-oi fno-oi-${side}`} style={{ '--w': `${width}%` } as CSSProperties}>
      <span>{fmtOi(value)}</span>
    </td>
  )
}

function ActivityCell({ activity }: { activity: StrikeRowOut['call'] }) {
  if (!activity) return <td className="fno-activity">{dash}</td>
  if (activity.strength === 'none' && (activity.state === 'unclear' || activity.state === 'no_data')) {
    return <td className="fno-activity muted">{activity.state === 'no_data' ? 'Data unavailable' : '\u2014'}</td>
  }
  const flagged = activity.flags.includes('oi_exceeds_volume')
  return (
    <td className="fno-activity" title={`OI change is x${activity.oi_multiple?.toFixed(1) ?? dash} of the chain's own yardstick and ${activity.oi_vs_typical?.toFixed(2) ?? dash}x a typical strike's OI on this side${flagged ? '. OI rose by more than the volume traded, so the figures disagree.' : ''}`}>
      <BiasTag bias={activity.bias}>{STATE_TEXT[activity.state] ?? activity.state}</BiasTag>
      <span className="fno-dots">{STRENGTH_DOTS[activity.strength]}</span>
      {flagged && <span className="fno-flag" aria-label="Figures disagree">!</span>}
    </td>
  )
}

const ROW_OPTIONS = [
  { value: '6', label: '\u00B16' },
  { value: '12', label: '\u00B112' },
  { value: '25', label: '\u00B125' },
  { value: 'all', label: 'Window' },
]

const SIDE_OPTIONS: { value: 'both' | 'ce' | 'pe'; label: string }[] = [
  { value: 'both', label: 'Both' },
  { value: 'ce', label: 'Calls' },
  { value: 'pe', label: 'Puts' },
]

function QuoteCell({ activity }: { activity: StrikeRowOut['call'] }) {
  if (!activity) return <td className="num">{dash}</td>
  const bad = activity.quote_quality.length > 0
  return (
    <td className={`num fno-quote ${bad ? 'fno-quote-bad' : ''}`} title={activity.quote_quality.join(', ')}>
      <strong>{fmtPrice(activity.ltp)}</strong>
      <span>{activity.bid == null || activity.ask == null ? 'One-sided quote' : `${fmtPrice(activity.bid)} / ${fmtPrice(activity.ask)}${activity.spread_pct == null ? '' : ` · ${fmtPct(activity.spread_pct, false)}`}`}</span>
      <span>Q {fmtOi(activity.bid_quantity)} / {fmtOi(activity.ask_quantity)} · V {fmtOi(activity.volume)}</span>
    </td>
  )
}

export function StrikeTable({ chain }: { chain: FnoChainOut }) {
  const [span, setSpan] = useState('12')
  const [side, setSide] = useState<'both' | 'ce' | 'pe'>('both')
  if (!chain.available) {
    return <Card title="Strike-wise activity" meta={<FreshnessChip meta={chain.meta} />}><Unavailable reason={chain.reason} /></Card>
  }
  const ce = side !== 'pe'
  const pe = side !== 'ce'
  const atmIndex = Math.max(0, chain.strikes.findIndex((row) => row.atm))
  const rows = span === 'all' ? chain.strikes : chain.strikes.slice(Math.max(0, atmIndex - Number(span)), atmIndex + Number(span) + 1)
  // One scale for both sides, so a longer bar always means more open interest.
  const maxOi = Math.max(0, ...rows.flatMap((r) => [r.call?.oi ?? 0, r.put?.oi ?? 0]))
  const meta = chain.captured_at ? `Captured ${fmtWhen(chain.captured_at)} IST` : ''
  return (
    <Card title="Strike-wise activity" meta={<>{meta} <FreshnessChip meta={chain.meta} /></>}>
      <div className="fno-table-tools">
        <Segmented options={ROW_OPTIONS} value={span} onChange={setSpan} label="Strikes each side of the ATM" />
        <Segmented options={SIDE_OPTIONS} value={side} onChange={setSide} label="Option side" />
        <span className="muted">Change is against the previous day. Dots show strength: one is weak, three strong. A red ! means OI rose by more than the volume.</span>
      </div>
      <ScrollArea label="Strike-wise activity">
        <table className="tbl chain fno-chain">
          <thead>
            <tr>
              {ce && <th colSpan={5} className="fno-side">Calls</th>}
              <th colSpan={2} />
              {pe && <th colSpan={5} className="fno-side">Puts</th>}
            </tr>
            <tr>
              {ce && <><th>Activity</th><th className="num">OI chg</th><th className="num">OI</th><th className="num">LTP</th><th className="num">Chg</th></>}
              <th className="strike">Strike</th>
              <th className="num" title="Put OI / call OI at this strike">PCR</th>
              {pe && <><th className="num">Chg</th><th className="num">LTP</th><th className="num">OI</th><th className="num">OI chg</th><th>Activity</th></>}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.strike} className={row.atm ? 'atm' : ''}>
                {ce && (
                  <>
                    <ActivityCell activity={row.call} />
                    <td className="num"><Trend value={row.call?.oi_change}>{fmtOiSigned(row.call?.oi_change)}</Trend></td>
                    <OiCell value={row.call?.oi ?? null} max={maxOi} side="ce" />
                    <QuoteCell activity={row.call} />
                    <td className="num"><Change value={row.call?.price_change_pct} /></td>
                  </>
                )}
                <td className="strike num"><strong>{fmtStrike(row.strike)}</strong>{row.atm && <span className="strike-tag">ATM</span>}</td>
                <td className="num muted fno-pcr">{row.pcr == null ? dash : row.pcr.toFixed(2)}</td>
                {pe && (
                  <>
                    <td className="num"><Change value={row.put?.price_change_pct} /></td>
                    <QuoteCell activity={row.put} />
                    <OiCell value={row.put?.oi ?? null} max={maxOi} side="pe" />
                    <td className="num"><Trend value={row.put?.oi_change}>{fmtOiSigned(row.put?.oi_change)}</Trend></td>
                    <ActivityCell activity={row.put} />
                  </>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </ScrollArea>
      <Note>{chain.notional_note} Bid/ask, spread and depth are observed liquidity. Call/put writing, buying, covering and unwinding are inferred from premium plus OI, never observed positions. Exact buyer, seller and short identity is not public at strike level.</Note>
    </Card>
  )
}

function Smile({ chain }: { chain: FnoChainOut }) {
  const points = chain.smile
  if (points.length < 3) return null
  const ivs = points.flatMap((p) => [p.call_iv, p.put_iv]).filter((v): v is number => v != null)
  const lowIv = Math.min(...ivs)
  const highIv = Math.max(...ivs)
  const lowK = points[0].strike
  const highK = points[points.length - 1].strike
  const sx = (k: number) => ((k - lowK) / (highK - lowK || 1)) * 100
  const sy = (iv: number) => 46 - ((iv - lowIv) / (highIv - lowIv || 1)) * 40
  const line = (pick: (p: (typeof points)[number]) => number | null) =>
    points.filter((p) => pick(p) != null).map((p) => `${sx(p.strike).toFixed(1)},${sy(pick(p) as number).toFixed(1)}`).join(' ')
  return (
    <svg className="fno-smile" viewBox="0 0 100 52" role="img" aria-label="Implied volatility by strike">
      <polyline className="fno-smile-ce" points={line((p) => p.call_iv)} />
      <polyline className="fno-smile-pe" points={line((p) => p.put_iv)} />
      {chain.atm != null && <line className="fno-smile-atm" x1={sx(chain.atm)} x2={sx(chain.atm)} y1="2" y2="48" />}
    </svg>
  )
}

export function VolatilityPanel({ vol, chain }: { vol: FnoVolatilityOut; chain: FnoChainOut }) {
  return (
    <Card title="Volatility and skew" meta={<FreshnessChip meta={vol.available ? vol.meta : chain.meta} />}>
      <div className="fno-vol-grid">
        <dl className="fno-dl">
          <Line label="India VIX">{vol.available ? `${vol.vix?.toFixed(2)} (${fmtPct(vol.vix_change_pct)})` : 'Data unavailable'}</Line>
          <Line label="VIX move vs its norm" hint="Latest daily move divided by the typical daily move of the last 20 sessions">{vol.vix_z == null ? dash : `${fmtSigned(vol.vix_z, 1)} z`}</Line>
          <Line label="ATM IV">{chain.atm_iv == null ? 'Data unavailable' : chain.atm_iv.toFixed(2)}</Line>
          <Line label="IV percentile">{chain.iv_context?.percentile != null ? `P${chain.iv_context.percentile.toFixed(0)} of ${chain.iv_context.samples} captures` : (chain.iv_context?.reason ?? 'Data unavailable')}</Line>
          <Line label="Skew (put IV - call IV)" hint="25-delta pair when the chain has deltas, otherwise the strikes half an expected move away">
            {chain.skew ? `${fmtSigned(chain.skew.skew, 2)} pts \u00B7 ${chain.skew.reading}` : 'Data unavailable'}
          </Line>
        </dl>
        {chain.available && chain.smile.length > 2 ? (
          <div>
            <Smile chain={chain} />
            <p className="fno-range-note"><span className="fno-key fno-key-ce" /> Call IV <span className="fno-key fno-key-pe" /> Put IV by strike; the vertical line is the ATM.</p>
          </div>
        ) : (
          <Unavailable reason="The IV smile needs a stored option chain." />
        )}
      </div>
      {!vol.available && <Note>{vol.reason}</Note>}
    </Card>
  )
}
