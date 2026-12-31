import { useEffect, useState, type CSSProperties } from 'react'
import { Link, useParams } from 'react-router'
import { PriceChart } from '../components/PriceChart.tsx'
import { Card, Change, DirectionTag, ErrorNote, Note, SampleBadge, ScrollArea, Segmented, Trend } from '../components/ui.tsx'
import { loadChart, loadExtras } from '../data/real.ts'
import { sampleChart, sampleExtras } from '../data/sample.ts'
import { DEMO } from '../demo.ts'
import { useQuery } from '../hooks/useQuery.ts'
import { dash, fmtDay, fmtOi, fmtPct, fmtPrice, fmtRatio, fmtStrike, fmtWhen, marketOpen, tone } from '../lib/format.ts'
import { useLive } from '../live/context.ts'
import type { ChainView, Chart, DetailExtras, DiscussionItem, PatternItem } from '../model.ts'

const POLL_MS = 30_000

const TIMEFRAMES = [
  { value: '1m', label: '1m' },
  { value: '5m', label: '5m' },
  { value: '15m', label: '15m' },
  { value: '60m', label: '1h' },
  { value: '1d', label: '1D' },
  { value: '1w', label: '1W' },
]

export function InstrumentDetail() {
  const { symbol = '' } = useParams()
  return <Detail key={symbol} symbol={symbol} />
}

function Detail({ symbol }: { symbol: string }) {
  const { versions, resync } = useLive()
  const [timeframe, setTimeframe] = useState(DEMO ? '15m' : '1d')
  const [chainSide, setChainSide] = useState<'both' | 'ce' | 'pe'>('both')
  const chartQuery = useQuery<Chart>(
    () => (DEMO ? Promise.resolve(sampleChart(timeframe)) : loadChart(symbol, timeframe)),
    [symbol, timeframe, versions.candle, versions.pattern],
  )
  const extrasQuery = useQuery<DetailExtras>(() => (DEMO ? Promise.resolve(sampleExtras) : loadExtras(symbol)), [symbol, resync])
  const reloadChart = chartQuery.reload
  const reloadExtras = extrasQuery.reload

  useEffect(() => {
    const refresh = () => {
      reloadChart()
      reloadExtras()
    }
    window.addEventListener('tradingagents:refresh', refresh)
    // Option chains and analysis runs raise no live events, so they are polled while the market is open.
    const timer = window.setInterval(() => { if (!DEMO && marketOpen(new Date())) reloadExtras() }, POLL_MS)
    return () => {
      window.removeEventListener('tradingagents:refresh', refresh)
      window.clearInterval(timer)
    }
  }, [reloadChart, reloadExtras])

  const chart = chartQuery.data
  const extras = extrasQuery.data
  const label = TIMEFRAMES.find((t) => t.value === timeframe)?.label ?? timeframe
  const lastClose = chart?.bars.at(-1)?.close ?? null
  const price = extras?.ltp ?? lastClose
  const leading = chart?.patterns.find((p) => p.status === 'holding')
  const active = chart?.patterns.filter((p) => p.status === 'holding').length ?? 0

  return (
    <>
      <Link to="/" className="back">
        &lt; Back to overview
      </Link>
      <div className="page-head">
        <div className="title-line">
          <h1>{symbol}</h1>
          <span className="price">{fmtPrice(price)}</span>
          {extras?.changePct != null && (
            <span className={`chip chip-${tone(extras.changePct) === 'down' ? 'red' : 'green'}`}><Trend value={extras.changePct}>{fmtPct(extras.changePct)}</Trend></span>
          )}
        </div>
        {DEMO && <SampleBadge />}
        <Link to={`/derivatives/${encodeURIComponent(symbol)}`} className="link-button">Derivatives view</Link>
      </div>

      <div className="grid-detail">
        <Card
          title="Price chart"
          meta={<Segmented label="Timeframe" options={TIMEFRAMES} value={timeframe} onChange={setTimeframe} />}
          className="span-chart"
        >
          {chartQuery.error && <ErrorNote error={chartQuery.error} onRetry={chartQuery.reload} />}
          {!chart && !chartQuery.error && <Note>Loading candles...</Note>}
          {chart && chart.bars.length === 0 && <Note>No stored candles for this timeframe yet.</Note>}
          {chart && chart.bars.length > 0 && <PriceChart chart={chart} timeframe={timeframe} />}
          {chart && (
            <div className="chart-note">
              <span><i className="legend-swatch complete" /> Historical / completed</span>
              <span><i className="legend-swatch partial" /> Live / incomplete</span>
              <span>Overlays: EMA 20/50/200, VWAP, support, resistance, signals</span>
            </div>
          )}
        </Card>

        <div className="side">
          <Card title="Signal" meta={<DirectionTag direction={leading?.direction ?? null} dot />}>
            <dl className="facts">
              <div>
                <dt>Timeframe</dt>
                <dd>{label}</dd>
              </div>
              <div>
                <dt>Nearest support</dt>
                <dd className="tone-up">{chart?.support != null ? fmtStrike(chart.support) : dash}</dd>
              </div>
              <div>
                <dt>Nearest resistance</dt>
                <dd className="tone-down">{chart?.resistance != null ? fmtStrike(chart.resistance) : dash}</dd>
              </div>
              <div>
                <dt>PCR</dt>
                <dd>{fmtRatio(extras?.pcr)}</dd>
              </div>
              <div>
                <dt>OI change</dt>
                <dd>
                  <Change value={extras?.oiChangePct} />
                </dd>
              </div>
              <div>
                <dt>Futures basis</dt>
                <dd>{extras?.basis ? `${extras.basis.label}, ${fmtStrike(extras.basis.points)} pts` : dash}</dd>
              </div>
            </dl>
          </Card>
          <Card title="Patterns detected" meta={`${active} active`}>
            <PatternList patterns={chart?.patterns ?? []} />
          </Card>
        </div>
      </div>

      <Card title="Option chain" meta={extras?.chain ? <ChainMeta chain={extras.chain} /> : undefined}>
        {extrasQuery.error && <ErrorNote error={extrasQuery.error} onRetry={extrasQuery.reload} />}
        {extras && !extras.chain && <Note>No stored option chain for this instrument.</Note>}
        {extras?.chain && (
          <>
            <div className="chain-tools">
              <Segmented
                label="Option side"
                options={[{ value: 'both', label: 'Both' }, { value: 'ce', label: 'CE' }, { value: 'pe', label: 'PE' }]}
                value={chainSide}
                onChange={setChainSide}
              />
              <span className="muted">Bars compare open interest across both sides. OI is not bullish or bearish by itself.</span>
            </div>
            <ChainTable chain={extras.chain} side={chainSide} />
          </>
        )}
      </Card>

      <Card title="Agent discussion" meta={extras?.sample.discussion ? 'Sample text for layout review' : undefined}>
        {extras && extras.discussion.length === 0 && <Note>No finished analysis run for this instrument yet.</Note>}
        {extras && <Discussion items={extras.discussion} />}
      </Card>
    </>
  )
}

function PatternList({ patterns }: { patterns: PatternItem[] }) {
  if (patterns.length === 0) return <Note>No stored pattern events for this timeframe.</Note>
  return (
    <ul className="items">
      {patterns.slice(0, 6).map((p) => (
        <li key={`${p.name}-${p.at}`} className="item item-split">
          <span>
            <strong>{p.name}</strong>
            <span className="muted block">{p.detail}</span>
          </span>
          <span className={p.status === 'holding' ? 'tone-up' : 'tone-down'}>{p.status === 'holding' ? 'Holding' : 'Failed'}</span>
        </li>
      ))}
    </ul>
  )
}

function ChainMeta({ chain }: { chain: ChainView }) {
  return (
    <span className="chain-meta">
      <span>Spot {fmtPrice(chain.spot)}</span>
      <span className="muted">Captured {fmtWhen(chain.capturedAt)}</span>
      <span className="seg">
        <button type="button" className="active" disabled>
          {fmtDay(chain.expiry)}
        </button>
      </span>
    </span>
  )
}

function OiBarCell({ value, max, side }: { value: number | null; max: number; side: 'ce' | 'pe' }) {
  const width = value != null && max > 0 ? Math.min(100, (value / max) * 100) : 0
  return <td className={`num oi-bar oi-bar-${side}`} style={{ '--w': `${width}%` } as CSSProperties}>{fmtOi(value)}</td>
}

function ChainTable({ chain, side }: { chain: ChainView; side: 'both' | 'ce' | 'pe' }) {
  const ce = side !== 'pe'
  const pe = side !== 'ce'
  const maxOi = Math.max(0, ...chain.rows.flatMap((r) => [r.ceOi ?? 0, r.peOi ?? 0]))
  return (
    <ScrollArea label="Option chain by strike">
      <table className="tbl chain">
        <thead>
          <tr>
            {ce && <th className="num">CE OI</th>}
            {ce && <th className="num wide-col">CE OI chg</th>}
            {ce && <th className="num">CE LTP</th>}
            <th className="num strike">Strike</th>
            {pe && <th className="num">PE LTP</th>}
            {pe && <th className="num wide-col">PE OI chg</th>}
            {pe && <th className="num">PE OI</th>}
          </tr>
        </thead>
        <tbody>
          {chain.rows.map((r) => (
            <tr key={r.strike} className={r.atm ? 'atm' : ''}>
              {ce && <OiBarCell value={r.ceOi} max={maxOi} side="ce" />}
              {ce && <td className="num wide-col"><Change value={r.ceOiChangePct} /></td>}
              {ce && <td className="num">{fmtPrice(r.ceLtp)}</td>}
              <td className="num strike">
                {fmtStrike(r.strike)}
                {r.atm && <span className="strike-tag">ATM</span>}
                {chain.maxPain === r.strike && <span className="strike-tag strike-tag-pain">Max pain</span>}
              </td>
              {pe && <td className="num">{fmtPrice(r.peLtp)}</td>}
              {pe && <td className="num wide-col"><Change value={r.peOiChangePct} /></td>}
              {pe && <OiBarCell value={r.peOi} max={maxOi} side="pe" />}
            </tr>
          ))}
        </tbody>
      </table>
    </ScrollArea>
  )
}

function Discussion({ items }: { items: DiscussionItem[] }) {
  return (
    <ul className="items">
      {items.map((d) => (
        <li key={d.id} className="item disc">
          <span className={`avatar avatar-${d.direction}`} aria-hidden="true" />
          <span>
            <span className="disc-head">
              <strong>{d.who}</strong> <DirectionTag direction={d.direction} /> <span className="muted">{d.time}</span>
            </span>
            <span className="disc-text">{d.text}</span>
          </span>
        </li>
      ))}
    </ul>
  )
}
