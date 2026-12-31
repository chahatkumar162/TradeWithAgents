import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { Card, Chip, DirectionTag, ErrorNote, Note, SampleBadge, Segmented } from '../components/ui.tsx'
import { loadReport, loadRuns } from '../data/real.ts'
import { sampleReport, sampleRuns } from '../data/sample.ts'
import { DEMO } from '../demo.ts'
import { useQuery } from '../hooks/useQuery.ts'
import { dash, fmtWhen } from '../lib/format.ts'
import { useLive } from '../live/context.ts'
import type { RunItem } from '../model.ts'

type Filter = 'all' | 'succeeded' | 'running' | 'failed'

const FILTERS: { value: Filter; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'succeeded', label: 'Finished' },
  { value: 'running', label: 'Running' },
  { value: 'failed', label: 'Failed' },
]

const matches = (run: RunItem, filter: Filter): boolean => {
  if (filter === 'all') return true
  if (filter === 'running') return run.status === 'running' || run.status === 'queued'
  if (filter === 'failed') return run.status === 'failed' || run.status === 'cancelled'
  return run.status === 'succeeded'
}

const firstSentence = (text: string | null): string => (text ? (text.match(/^.*?[.!?](\s|$)/)?.[0] ?? text).trim() : dash)
const ACTIVE_POLL_MS = 15_000

export function Agents() {
  const { resync } = useLive()
  const runs = useQuery<RunItem[]>(() => (DEMO ? Promise.resolve(sampleRuns) : loadRuns()), [resync])
  const reloadRuns = runs.reload
  // Runs raise no live events; poll only while one is queued or running.
  const active = (runs.data ?? []).some((r) => r.status === 'queued' || r.status === 'running')
  useEffect(() => {
    if (!active || DEMO) return
    const timer = window.setInterval(reloadRuns, ACTIVE_POLL_MS)
    return () => window.clearInterval(timer)
  }, [active, reloadRuns])
  const [filter, setFilter] = useState<Filter>('all')
  const [chosen, setChosen] = useState<number | null>(null)
  const [search, setSearch] = useState('')

  const shown = (runs.data ?? []).filter((r) => {
    const matchesSearch = !search.trim() || r.symbol.toLowerCase().includes(search.trim().toLowerCase()) || r.focus.toLowerCase().includes(search.trim().toLowerCase())
    return matches(r, filter) && matchesSearch
  })
  const selected = shown.find((r) => r.id === chosen) ?? shown[0] ?? null

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Agents</h1>
          <p className="sub">Analysis runs and what the agents decided. Analysis only, not an order.</p>
        </div>
        {DEMO && <SampleBadge />}
      </div>
      {runs.error && <ErrorNote error={runs.error} onRetry={runs.reload} />}
      {!runs.data && !runs.error && <Note>Loading runs...</Note>}
      {runs.data && (
        <div className="grid-agents">
          <Card title="Analysis runs" meta="Latest 50" className="runs-card">
            <div className="card-pad agents-tools">
              <Segmented label="Run status" options={FILTERS} value={filter} onChange={setFilter} />
              <label className="search-field agents-search">
                <span className="sr-only">Search runs</span>
                <input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search symbol or focus" />
              </label>
            </div>
            {shown.length === 0 ? (
              <Note>No runs here yet. Queue one from the API (POST /api/v1/analysis-runs).</Note>
            ) : (
              <ul className="items">
                {shown.map((r) => (
                  <li key={r.id}>
                    <button type="button" className={`run ${r.id === selected?.id ? 'selected' : ''}`} onClick={() => setChosen(r.id)}>
                      <span className="item-split">
                        <strong>{r.symbol}</strong>
                        <span className="muted">{fmtWhen(r.createdAt)}</span>
                      </span>
                      <span className="item-split">
                        <span className="muted">Trade date {r.tradeDate}</span>
                        {r.direction ? <DirectionTag direction={r.direction} /> : <RunStatus status={r.status} />}
                      </span>
                      {r.focus && <span className="muted run-focus">Focus: {r.focus}</span>}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Card>
          <div className="col">
            <Summary runs={shown} />
            <Verdicts runs={shown} />
            {selected && <RunDetail key={selected.id} run={selected} />}
          </div>
        </div>
      )}
    </>
  )
}

function RunStatus({ status }: { status: RunItem['status'] }) {
  const label = status === 'queued' ? 'Queued' : status === 'running' ? 'Running' : status === 'cancelled' ? 'Cancelled' : status
  return <Chip tone={status === 'failed' || status === 'cancelled' ? 'red' : status === 'queued' || status === 'running' ? 'amber' : 'grey'}>{label}</Chip>
}

function Summary({ runs }: { runs: RunItem[] }) {
  const done = runs.filter((r) => r.direction)
  const count = (d: string) => done.filter((r) => r.direction === d).length
  const pct = (n: number) => (done.length ? Math.round((n / done.length) * 100) : 0)
  const boxes = [
    { label: 'Runs with a verdict', value: done.length, sub: `${runs.length} listed` },
    { label: 'Bullish', value: count('bullish'), sub: `${pct(count('bullish'))} percent` },
    { label: 'Bearish', value: count('bearish'), sub: `${pct(count('bearish'))} percent` },
    { label: 'Neutral', value: count('neutral'), sub: `${pct(count('neutral'))} percent` },
  ]
  return (
    <Card title="Summary" meta={`${runs.length} runs`}>
      <div className="stats">
        {boxes.map((b) => (
          <div key={b.label} className="stat">
            <span className="kpi-label">{b.label}</span>
            <strong className="kpi-value">{b.value}</strong>
            <span className="kpi-sub">{b.sub}</span>
          </div>
        ))}
      </div>
    </Card>
  )
}

function Verdicts({ runs }: { runs: RunItem[] }) {
  const rows = runs.filter((r) => r.status === 'succeeded').slice(0, 8)
  if (rows.length === 0) return null
  return (
    <Card title="Verdict by instrument" meta={`Showing ${rows.length} of ${runs.length}`}>
      <div className="table-scroll">
        <table className="tbl">
          <thead>
            <tr>
              <th>Symbol</th>
              <th>Verdict</th>
              <th>Rating</th>
              <th className="wide-col">Key reason</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td className="sym">
                  <Link to={`/instruments/${encodeURIComponent(r.symbol)}`}>{r.symbol}</Link>
                </td>
                <td>
                  <DirectionTag direction={r.direction} dot />
                </td>
                <td>{r.rating ?? dash}</td>
                <td className="muted wide-col">{firstSentence(r.decision)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  )
}

function RunDetail({ run }: { run: RunItem }) {
  const report = useQuery<string | null>(
    () => (run.status !== 'succeeded' ? Promise.resolve(null) : DEMO ? Promise.resolve(sampleReport) : loadReport(run.id)),
    [run.id],
  )
  return (
    <Card
      title={`${run.symbol} run`}
      meta={
        <>
          <Chip tone={run.status === 'succeeded' ? 'green' : run.status === 'failed' ? 'red' : 'amber'}>{run.status}</Chip>
          <Link to={`/instruments/${encodeURIComponent(run.symbol)}`} className="link-button">
            Open instrument
          </Link>
        </>
      }
    >
      <div className="card-pad">
        <dl className="run-facts">
          <div><dt>Trade date</dt><dd>{run.tradeDate}</dd></div>
          <div><dt>Status</dt><dd>{run.status}</dd></div>
          <div><dt>Queued</dt><dd>{fmtWhen(run.createdAt)}</dd></div>
          <div><dt>Started</dt><dd>{run.startedAt ? fmtWhen(run.startedAt) : dash}</dd></div>
          <div><dt>Finished</dt><dd>{run.finishedAt ? fmtWhen(run.finishedAt) : dash}</dd></div>
        </dl>
        {run.analysts.length > 0 && (
          <div className="analyst-list">
            {run.analysts.map((analyst) => <Chip key={analyst} tone="grey">{analyst}</Chip>)}
          </div>
        )}
        {run.focus && <p className="run-focus-detail"><strong>Focus:</strong> {run.focus}</p>}
        {run.error && <ErrorNote error={new Error(run.error)} />}
        {run.decision && (
          <>
            <p className="section-label">Final decision {run.rating ? `(${run.rating})` : ''}</p>
            <p className="prose">{run.decision}</p>
          </>
        )}
        {report.error && <ErrorNote error={report.error} onRetry={report.reload} />}
        {report.data && (
          <>
            <p className="section-label">Full report</p>
            <Report text={report.data} />
          </>
        )}
        {!run.decision && !run.error && <Note>The run has not finished.</Note>}
      </div>
    </Card>
  )
}

function Report({ text }: { text: string }) {
  return (
    <div className="report">
      {text.split('\n').map((line, i) => {
        const heading = line.match(/^#{1,6}\s+(.*)$/)
        if (heading) return <h3 key={i}>{heading[1]}</h3>
        return line.trim() ? <p key={i}>{line}</p> : null
      })}
    </div>
  )
}
