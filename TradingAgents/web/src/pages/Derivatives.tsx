import { useEffect, useState, type KeyboardEvent } from 'react'
import { Link, Navigate, useNavigate, useParams, useSearchParams } from 'react-router'
import { get, post } from '../api/client.ts'
import type { FnoAnalysisOut, FnoUnderlyingOut } from '../api/types.ts'
import { Change, Chip, ErrorNote, SampleBadge } from '../components/ui.tsx'
import { DEMO } from '../demo.ts'
import { LevelsPanel, Snapshot, StrikeTable, VolatilityPanel } from '../fno/Chain.tsx'
import { MonitorPanel, ParticipantsPanel } from '../fno/Flows.tsx'
import { MethodPanel } from '../fno/Method.tsx'
import { HealthPanel, VerdictPanel } from '../fno/Verdict.tsx'
import { useQuery } from '../hooks/useQuery.ts'
import { dash, fmtDay, fmtPrice, fmtRatio, fmtSigned, fmtStrike, marketOpen, titleCase } from '../lib/format.ts'
import { useLive } from '../live/context.ts'

const QUICK = ['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'SENSEX']
const POLL_MS = 30_000
const VIEWS = [
  { value: 'summary', label: 'Summary' },
  { value: 'chain', label: 'Chain' },
  { value: 'flows', label: 'Flows' },
  { value: 'participants', label: 'Participants' },
  { value: 'volatility', label: 'Volatility' },
  { value: 'method', label: 'Data & method' },
] as const
type View = (typeof VIEWS)[number]['value']

async function loadAnalysis(symbol: string, expiry: string | undefined): Promise<FnoAnalysisOut> {
  if (DEMO) return (await import('../data/fnoSample.json')).default as unknown as FnoAnalysisOut
  return get<FnoAnalysisOut>(`/instruments/${encodeURIComponent(symbol)}/fno-analysis`, { expiry })
}

async function loadUnderlyings(): Promise<FnoUnderlyingOut[]> {
  if (DEMO) return QUICK.map((symbol) => ({ symbol, kind: 'index' as const, nearest_expiry: '2026-12-29', lot_size: 0 }))
  return (await get<{ items: FnoUnderlyingOut[] }>('/fno/underlyings')).items
}

export function DerivativesIndex() {
  return <Navigate to="/derivatives/NIFTY" replace />
}

function KeyStrip({ data }: { data: FnoAnalysisOut }) {
  const label = data.verdict.label
  const direction = label.includes('bull') ? 'bullish' : label.includes('bear') ? 'bearish' : 'neutral'
  return (
    <dl className="fno-strip" aria-label="Key figures">
      <div><dt>Verdict</dt><dd className={`dir dir-${direction}`}>{titleCase(label)}{data.verdict.score != null && ` ${fmtSigned(data.verdict.score, 0)}`}</dd></div>
      <div><dt>Spot</dt><dd>{fmtPrice(data.spot.close)} <Change value={data.spot.change_pct} /></dd></div>
      <div><dt>PCR</dt><dd>{fmtRatio(data.chain.pcr?.total)}</dd></div>
      <div><dt>ATM IV</dt><dd>{data.chain.atm_iv == null ? dash : data.chain.atm_iv.toFixed(1)}</dd></div>
      <div><dt>Max pain</dt><dd>{fmtStrike(data.chain.max_pain?.strike)}</dd></div>
    </dl>
  )
}

function ViewTabs({ view, onChange }: { view: View; onChange: (next: View) => void }) {
  const move = (event: KeyboardEvent<HTMLDivElement>) => {
    const index = VIEWS.findIndex((item) => item.value === view)
    const keys: Record<string, number> = { ArrowRight: index + 1, ArrowLeft: index - 1, Home: 0, End: VIEWS.length - 1 }
    if (!(event.key in keys)) return
    event.preventDefault()
    const next = VIEWS[(keys[event.key] + VIEWS.length) % VIEWS.length].value
    onChange(next)
    document.getElementById(`fno-tab-${next}`)?.focus()
  }
  return (
    <div className="fno-tabs" role="tablist" aria-label="Derivatives sections" onKeyDown={move}>
      {VIEWS.map((item) => (
        <button key={item.value} id={`fno-tab-${item.value}`} type="button" role="tab" aria-selected={item.value === view}
                aria-controls="fno-panel" tabIndex={item.value === view ? 0 : -1}
                className={item.value === view ? 'active' : ''} onClick={() => onChange(item.value)}>
          {item.label}
        </button>
      ))}
    </div>
  )
}

export function Derivatives() {
  const { symbol = 'NIFTY' } = useParams()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const [syncing, setSyncing] = useState(false)
  const [syncError, setSyncError] = useState<string | null>(null)
  const [capturing, setCapturing] = useState(false)
  const [captureMessage, setCaptureMessage] = useState<string | null>(null)
  const expiry = params.get('expiry') ?? undefined
  const view: View = VIEWS.find((item) => item.value === params.get('view'))?.value ?? 'summary'
  const setParam = (key: string, value: string | null, replace = false) => setParams((current) => {
    const next = new URLSearchParams(current)
    if (value) next.set(key, value)
    else next.delete(key)
    return next
  }, { replace })
  const { resync } = useLive()
  const underlyings = useQuery<FnoUnderlyingOut[]>(loadUnderlyings, [])
  // Chain captures raise no live events: the page polls during market hours and re-reads after a reconnect.
  const query = useQuery<FnoAnalysisOut>(() => loadAnalysis(symbol, expiry), [symbol, expiry, resync])
  const { data, error, reload } = query

  useEffect(() => {
    const refresh = () => reload()
    window.addEventListener('tradingagents:refresh', refresh)
    const timer = window.setInterval(() => { if (marketOpen(new Date())) reload() }, POLL_MS)
    return () => {
      window.removeEventListener('tradingagents:refresh', refresh)
      window.clearInterval(timer)
    }
  }, [reload])

  const list = underlyings.data ?? []
  const indices = list.filter((item) => item.kind === 'index')
  const stocks = list.filter((item) => item.kind === 'stock')
  const go = (next: string) => navigate(`/derivatives/${encodeURIComponent(next)}`)
  const syncParticipants = async () => {
    setSyncing(true)
    setSyncError(null)
    try {
      await post('/participants/sync')
      reload()
    } catch (syncFailure) {
      setSyncError(syncFailure instanceof Error ? syncFailure.message : 'Participant sync failed.')
    } finally {
      setSyncing(false)
    }
  }
  const captureDhan = async () => {
    setCapturing(true)
    setCaptureMessage(null)
    try {
      const captured = await post<{ ok: boolean; chains: { quotes: number }[]; futures: unknown[]; failures: { reason: string }[] }>('/fno/capture', {
        symbols: [symbol], expiry_count: 2, future_count: 1,
      })
      setCaptureMessage(captured.ok
        ? `Captured ${captured.chains.length} option chains and ${captured.futures.length} futures.`
        : (captured.failures[0]?.reason ?? 'No F&O data was captured.'))
      reload()
    } catch (captureFailure) {
      setCaptureMessage(captureFailure instanceof Error ? captureFailure.message : 'Dhan capture failed.')
    } finally {
      setCapturing(false)
    }
  }

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Derivatives</h1>
          <p className="sub">{DEMO ? 'Sample data for layout review. Not live values.' : 'Futures, option chain, participants and a rule-based verdict, with the age of every figure.'}</p>
        </div>
        {DEMO && <SampleBadge />}
      </div>

      <div className="fno-controls">
        <div className="seg" role="group" aria-label="Quick pick">
          {QUICK.map((item) => (
            <button key={item} type="button" className={item === symbol.toUpperCase() ? 'active' : ''} aria-pressed={item === symbol.toUpperCase()} onClick={() => go(item)}>{item}</button>
          ))}
        </div>
        <label className="select fno-select">
          <span className="sr-only">Underlying</span>
          <select value={symbol.toUpperCase()} onChange={(event) => go(event.target.value)} disabled={list.length === 0}>
            {!list.some((item) => item.symbol.toUpperCase() === symbol.toUpperCase()) && <option value={symbol.toUpperCase()}>{symbol.toUpperCase()}</option>}
            <optgroup label="Indices">
              {indices.map((item) => <option key={item.symbol} value={item.symbol}>{item.symbol}</option>)}
            </optgroup>
            <optgroup label={`Stocks (${stocks.length})`}>
              {stocks.map((item) => <option key={item.symbol} value={item.symbol}>{item.symbol}</option>)}
            </optgroup>
          </select>
        </label>
        {data && (
          <label className="select fno-select">
            <span className="sr-only">Expiry</span>
            <select value={data.instrument.expiry ?? ''} onChange={(event) => setParam('expiry', event.target.value || null)}>
              {data.instrument.expiries.map((item) => (
                <option key={item.expiry} value={item.expiry}>{fmtDay(item.expiry)} {item.expiry.slice(0, 4)} · {item.series} · {item.days}d</option>
              ))}
            </select>
          </label>
        )}
        {data && (
          <span className="fno-instrument">
            <Chip tone="grey" dot={false}>{data.instrument.kind}</Chip>
            <span className="muted">{data.instrument.display_name} · lot {data.instrument.lot_size ?? 'n/a'} · {data.instrument.listed_strikes} strikes · step {data.instrument.listed_steps.length ? data.instrument.listed_steps.join('/') : 'n/a'}</span>
          </span>
        )}
        <Link className="link-button fno-back" to={`/instruments/${encodeURIComponent(symbol)}`}>Price chart</Link>
        <button type="button" className="refresh-button" onClick={captureDhan} disabled={capturing}
                title="Explicit one-cycle request to Dhan for the two nearest option expiries and nearest future. Requires the paid Data API.">
          {capturing ? 'Capturing Dhan…' : 'Capture Dhan'}
        </button>
      </div>

      {captureMessage && <div className="fno-capture-note" role="status">{captureMessage}</div>}

      {error && (data ? <div className="stale-banner" role="status">Cached data is shown. <span>{error.message}</span><button type="button" onClick={reload}>Retry</button></div> : <ErrorNote error={error} onRetry={reload} />)}
      {!data && !error && <div className="table-skeleton" aria-label="Loading derivatives"><span /><span /><span /><span /></div>}
      {data && (
        <>
          <div className="fno-sticky">
            <KeyStrip data={data} />
            <ViewTabs view={view} onChange={(next) => setParam('view', next === 'summary' ? null : next, true)} />
          </div>
          <div id="fno-panel" className="fno-page" role="tabpanel" aria-labelledby={`fno-tab-${view}`}>
            {view === 'summary' && (
              <>
                <VerdictPanel verdict={data.verdict} sample={DEMO} />
                <Snapshot data={data} />
                <LevelsPanel chain={data.chain} />
              </>
            )}
            {view === 'chain' && <StrikeTable chain={data.chain} />}
            {view === 'flows' && <MonitorPanel monitor={data.monitor} />}
            {view === 'participants' && <ParticipantsPanel data={data.participants} onSync={syncParticipants} syncing={syncing} syncError={syncError} />}
            {view === 'volatility' && <VolatilityPanel vol={data.volatility} chain={data.chain} />}
            {view === 'method' && (
              <>
                <HealthPanel rows={data.health} />
                <MethodPanel />
              </>
            )}
            <p className="muted fno-caveat">{data.caveat}</p>
          </div>
        </>
      )}
    </>
  )
}
