import { useState } from 'react'
import { Card, ErrorNote, Note, Segmented } from '../components/ui.tsx'
import { loadAlerts, scanAlerts } from '../data/real.ts'
import { sampleOverview } from '../data/sample.ts'
import { DEMO } from '../demo.ts'
import { useQuery } from '../hooks/useQuery.ts'
import { useLive } from '../live/context.ts'
import type { AlertScanOut } from '../api/types.ts'
import { fmtClock } from '../lib/format.ts'

type Status = 'open' | 'invalidated' | 'withdrawn' | 'all'

const STATUSES: { value: Status; label: string }[] = [
  { value: 'open', label: 'Open' },
  { value: 'invalidated', label: 'Invalidated' },
  { value: 'withdrawn', label: 'Withdrawn' },
  { value: 'all', label: 'All' },
]

export function Alerts() {
  const { versions } = useLive()
  const [status, setStatus] = useState<Status>('open')
  const [search, setSearch] = useState('')
  const [scan, setScan] = useState<{ running: boolean; result: AlertScanOut | null; error: string | null }>({ running: false, result: null, error: null })
  const { data, error, reload } = useQuery(() => {
    if (DEMO) {
      const statusMatch = status === 'all' || status === 'open'
      return Promise.resolve(statusMatch ? sampleOverview.alerts : [])
    }
    return loadAlerts(status)
  }, [status, versions.alert])

  const runScan = async () => {
    setScan((value) => ({ ...value, running: true, error: null }))
    try {
      const result: AlertScanOut = DEMO
        ? {
            scanned_at: new Date().toISOString(),
            all_ok: true,
            caveat: 'Sample scan for layout review.',
            results: [
              { symbol: 'NIFTY 50', timeframe: '15m', ok: true, freshness: { state: 'fresh', detail: 'Sample data' }, raised: [], invalidated: 0, withdrawn: 0, error: null },
              { symbol: 'BANKNIFTY', timeframe: '15m', ok: true, freshness: { state: 'fresh', detail: 'Sample data' }, raised: [], invalidated: 0, withdrawn: 0, error: null },
            ],
          }
        : await scanAlerts()
      setScan({ running: false, result, error: null })
      reload()
    } catch (caught) {
      setScan((value) => ({ ...value, running: false, error: caught instanceof Error ? caught.message : 'Alert scan failed.' }))
    }
  }

  const visible = (data ?? []).filter((alert) => {
    const needle = search.trim().toLowerCase()
    return !needle || `${alert.title} ${alert.detail}`.toLowerCase().includes(needle)
  })
  return (
    <>
      <div className="page-head">
        <div>
          <h1>Alerts</h1>
          <p className="sub">Raised from stored pattern events. Nothing is sent anywhere, and none is a recommendation.</p>
        </div>
      </div>
      {scan.result && (
        <div className={`scan-strip ${scan.result.all_ok ? 'scan-ok' : 'scan-warning'}`} role="status">
          <div><span>Last scan</span><strong>{fmtClock(new Date(scan.result.scanned_at))} IST</strong></div>
          <div><span>Watchlist</span><strong>{scan.result.all_ok ? 'Fresh' : 'Needs review'}</strong></div>
          <div><span>Checked</span><strong>{scan.result.results.length} instruments</strong></div>
        </div>
      )}
      {scan.error && <ErrorNote error={new Error(scan.error)} />}
      <Card title="Alerts" meta={<Segmented label="Alert status" options={STATUSES} value={status} onChange={setStatus} />}>
        <div className="alerts-tools">
          <label className="search-field">
            <span className="sr-only">Search alerts</span>
            <input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search symbol or pattern" />
          </label>
          <button type="button" className="scan-button" onClick={runScan} disabled={scan.running}>
            {scan.running ? 'Scanning...' : 'Scan watchlist'}
          </button>
        </div>
        {error && <ErrorNote error={error} onRetry={reload} />}
        {!data && !error && <Note>Loading alerts...</Note>}
        {data && visible.length === 0 && <Note>No alerts match this status or search.</Note>}
        {visible.length > 0 && (
          <ul className="items">
            {visible.map((a) => (
              <li key={a.id} className={`item bar bar-${a.tone}`}>
                <strong>{a.title}</strong>
                <span className="muted">{a.detail}</span>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </>
  )
}
