import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { InstrumentTable } from '../components/InstrumentTable.tsx'
import { MarketSentiment } from '../components/MarketSentiment.tsx'
import { Card, ErrorNote, Note, SampleBadge } from '../components/ui.tsx'
import { loadOverview } from '../data/real.ts'
import { sampleOverview, samplePulse } from '../data/sample.ts'
import { DEMO } from '../demo.ts'
import { useQuery } from '../hooks/useQuery.ts'
import { fmtDay, fmtPct, fmtRatio, fmtStrike, tone } from '../lib/format.ts'
import { useLive } from '../live/context.ts'
import type { InstrumentRow, Overview as OverviewData } from '../model.ts'
import { get } from '../api/client.ts'
import type { MarketPulseOut } from '../api/types.ts'

const TABLE_ROWS = 10
const OI_ROWS = 4

type DirectionFilter = 'all' | 'bullish' | 'bearish' | 'neutral'
type SortKey = 'symbol' | 'ltp' | 'changePct' | 'pcr' | 'oiChange'

export function Overview() {
  const { version, resync } = useLive()
  const [search, setSearch] = useState('')
  const [direction, setDirection] = useState<DirectionFilter>('all')
  const [sortKey, setSortKey] = useState<SortKey>('symbol')
  const [sortAscending, setSortAscending] = useState(true)
  const pulse = useQuery<MarketPulseOut>(() => (DEMO ? Promise.resolve(samplePulse) : get<MarketPulseOut>('/market-pulse')), [resync])
  const query = useQuery<OverviewData>(() => {
    const load = DEMO ? Promise.resolve(sampleOverview) : loadOverview()
    return load
  }, [version])
  const { data, error } = query
  const reload = query.reload
  const reloadPulse = pulse.reload

  useEffect(() => {
    const refresh = () => {
      reload()
      reloadPulse()
    }
    window.addEventListener('tradingagents:refresh', refresh)
    return () => window.removeEventListener('tradingagents:refresh', refresh)
  }, [reload, reloadPulse])

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Overview</h1>
          <p className="sub">{DEMO ? 'Sample data for layout review. Not live values.' : 'Stored data for the watchlist.'}</p>
        </div>
        {data && (data.sample.rows || data.sample.alerts) && <SampleBadge />}
      </div>
      {error && (
        data
          ? <div className="stale-banner" role="status">Cached data is shown. <span>{error.message}</span><button type="button" onClick={query.reload}>Retry</button></div>
          : <ErrorNote error={error} onRetry={query.reload} />
      )}
      <MarketSentiment pulse={pulse.data} error={pulse.error} onRetry={pulse.reload} />
      {!data && !error && <div className="table-skeleton" aria-label="Loading watchlist"><span /><span /><span /><span /></div>}
      {data && (
        <OverviewBody
          data={data}
          search={search}
          direction={direction}
          sortKey={sortKey}
          sortAscending={sortAscending}
          onSearch={setSearch}
          onDirection={setDirection}
          onSort={(key) => {
            if (sortKey === key) setSortAscending((value) => !value)
            else {
              setSortKey(key)
              setSortAscending(true)
            }
          }}
        />
      )}
    </>
  )
}

function OverviewBody({
  data,
  search,
  direction,
  sortKey,
  sortAscending,
  onSearch,
  onDirection,
  onSort,
}: {
  data: OverviewData
  search: string
  direction: DirectionFilter
  sortKey: SortKey
  sortAscending: boolean
  onSearch: (value: string) => void
  onDirection: (value: DirectionFilter) => void
  onSort: (value: SortKey) => void
}) {
  const oiRows = data.rows.filter((r) => r.oi).slice(0, OI_ROWS)
  const visibleRows = filterAndSortRows(data.rows, search, direction, sortKey, sortAscending)

  if (data.rows.length === 0) {
    return <Note>The watchlist is empty. Add instruments with the watchlist API or CLI, then reload.</Note>
  }

  return (
    <>

      <div className="grid-main">
        <div className="col">
          <Card title="Instruments" meta={`Showing ${Math.min(TABLE_ROWS, visibleRows.length)} of ${data.rows.length}`}>
            <div className="table-tools">
              <label className="search-field">
                <span className="sr-only">Search instruments</span>
                <input value={search} onChange={(event) => onSearch(event.target.value)} placeholder="Search symbol or pattern" />
              </label>
              <div className="seg direction-filter" role="group" aria-label="Filter by signal">
                {(['all', 'bullish', 'bearish', 'neutral'] as DirectionFilter[]).map((value) => (
                  <button key={value} type="button" className={direction === value ? 'active' : ''} aria-pressed={direction === value} onClick={() => onDirection(value)}>
                    {value === 'all' ? 'All' : value[0].toUpperCase() + value.slice(1)}
                  </button>
                ))}
              </div>
            </div>
            {visibleRows.length === 0 ? (
              <Note>No instruments match the search and signal filters.</Note>
            ) : (
              <InstrumentTable rows={visibleRows.slice(0, TABLE_ROWS)} sortKey={sortKey} sortAscending={sortAscending} onSort={onSort} />
            )}
            <Link to="/instruments" className="card-foot">
              View all {data.rows.length} instruments
            </Link>
          </Card>
        </div>
        <div className="col">
          <Card title="Alerts" meta={`${data.alerts.length} open`}>
            {data.alerts.length === 0 ? (
              <Note>No open alerts.</Note>
            ) : (
              <ul className="items">
                {data.alerts.slice(0, 6).map((a) => (
                  <li key={a.id} className={`item bar bar-${a.tone}`}>
                    <strong>{a.title}</strong>
                    <span className="muted">{a.detail}</span>
                  </li>
                ))}
              </ul>
            )}
          </Card>
          <Card title="News and sentiment" meta={data.sample.news ? <SampleBadge /> : 'Last 24 hours'}>
            {data.news.length === 0 ? (
              <Note>No stored headlines on the dashboard yet.</Note>
            ) : (
            <ul className="items">
              {data.news.map((n) => (
                <li key={n.id} className="item">
                  <strong>{n.title}</strong>
                  <span className="muted">
                    <span className={`sent sent-${n.sentiment}`}>
                      <i className="dot" />
                      {n.sentiment[0].toUpperCase() + n.sentiment.slice(1)}
                    </span>{' '}
                    {n.source}, {n.time}
                  </span>
                </li>
              ))}
            </ul>
            )}
          </Card>
        </div>
      </div>
      <MarketOiSection rows={oiRows} />
    </>
  )
}

function MarketOiSection({ rows }: { rows: InstrumentRow[] }) {
  if (rows.length === 0) return <Card title="OI summary" meta="No stored option data"><Note>No stored OI snapshot is available.</Note></Card>
  return (
    <Card title="OI summary" meta={<Link to="/derivatives/NIFTY" className="link-button">Open Derivatives</Link>}>
      <OiSummary rows={rows} />
    </Card>
  )
}

type SortKeyLocal = 'symbol' | 'ltp' | 'changePct' | 'pcr' | 'oiChange'

function filterAndSortRows(
  rows: InstrumentRow[],
  search: string,
  direction: DirectionFilter,
  sortKey: SortKeyLocal,
  ascending: boolean,
): InstrumentRow[] {
  const needle = search.trim().toLowerCase()
  const filtered = rows.filter((row) => {
    const searchMatch = !needle || row.symbol.toLowerCase().includes(needle) || (row.pattern ?? '').toLowerCase().includes(needle)
    const directionMatch = direction === 'all' || row.direction === direction
    return searchMatch && directionMatch
  })
  return [...filtered].sort((left, right) => {
    let compared = 0
    if (sortKey === 'symbol') compared = left.symbol.localeCompare(right.symbol)
    if (sortKey === 'ltp') compared = (left.ltp ?? -Infinity) - (right.ltp ?? -Infinity)
    if (sortKey === 'changePct') compared = (left.changePct ?? -Infinity) - (right.changePct ?? -Infinity)
    if (sortKey === 'pcr') compared = (left.pcr ?? -Infinity) - (right.pcr ?? -Infinity)
    if (sortKey === 'oiChange') compared = (left.oi?.oiChangePct ?? -Infinity) - (right.oi?.oiChangePct ?? -Infinity)
    return ascending ? compared : -compared
  })
}

function OiSummary({ rows }: { rows: InstrumentRow[] }) {
  return (
    <>
      <div className="table-scroll only-wide">
        <table className="tbl">
          <thead>
            <tr>
              <th>Index</th>
              <th className="num">PCR</th>
              <th className="num">Expiry</th>
              <th className="num">Call wall</th>
              <th className="num">Put wall</th>
              <th className="num">OI chg</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.symbol}>
                <td className="sym">{r.symbol}</td>
                <td className="num">{fmtRatio(r.pcr)}</td>
                <td className="num">{r.oi ? fmtDay(r.oi.expiry) : ''}</td>
                <td className="num tone-down">{r.oi?.callWall != null ? `${fmtStrike(r.oi.callWall)} CE` : ''}</td>
                <td className="num tone-up">{r.oi?.putWall != null ? `${fmtStrike(r.oi.putWall)} PE` : ''}</td>
                <td className={`num tone-${tone(r.oi?.oiChangePct)}`}>{fmtPct(r.oi?.oiChangePct)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ul className="rows only-narrow">
        {rows.map((r) => (
          <li key={r.symbol} className="row">
            <span className="row-main">
              <strong>{r.symbol}</strong>
              <span className="row-sub muted">
                Call {fmtStrike(r.oi?.callWall)} CE, Put {fmtStrike(r.oi?.putWall)} PE
              </span>
            </span>
            <span className="row-end">
              <strong>PCR {fmtRatio(r.pcr)}</strong>
              <span className="muted">{r.oi ? `Expiry ${fmtDay(r.oi.expiry)}` : ''}</span>
            </span>
          </li>
        ))}
      </ul>
    </>
  )
}
