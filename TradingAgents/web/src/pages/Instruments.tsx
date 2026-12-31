import { useState, type FormEvent } from 'react'
import { InstrumentTable } from '../components/InstrumentTable.tsx'
import { Card, ErrorNote, Note, SampleBadge } from '../components/ui.tsx'
import { addWatchlist, loadOverview, removeWatchlist } from '../data/real.ts'
import { sampleOverview } from '../data/sample.ts'
import { DEMO } from '../demo.ts'
import { useQuery } from '../hooks/useQuery.ts'
import { useLive } from '../live/context.ts'
import type { InstrumentRow, Overview } from '../model.ts'

type DirectionFilter = 'all' | 'bullish' | 'bearish' | 'neutral'
type SortKey = 'symbol' | 'ltp' | 'changePct' | 'pcr' | 'oiChange'

export function Instruments() {
  const { version } = useLive()
  const { data, error, reload } = useQuery<Overview>(() => (DEMO ? Promise.resolve(sampleOverview) : loadOverview()), [version])
  const [search, setSearch] = useState('')
  const [direction, setDirection] = useState<DirectionFilter>('all')
  const [sortKey, setSortKey] = useState<SortKey>('symbol')
  const [ascending, setAscending] = useState(true)
  const [symbol, setSymbol] = useState('')
  const [actionError, setActionError] = useState<string | null>(null)
  const [actionBusy, setActionBusy] = useState(false)
  return (
    <>
      <div className="page-head">
        <div>
          <h1>Instruments</h1>
          <p className="sub">Every instrument on the watchlist, with its latest stored signal.</p>
        </div>
        {DEMO && <SampleBadge />}
      </div>
      {error && (
        data
          ? <div className="stale-banner" role="status">Cached watchlist is shown. <span>{error.message}</span><button type="button" onClick={reload}>Retry</button></div>
          : <ErrorNote error={error} onRetry={reload} />
      )}
      {!data && !error && <div className="table-skeleton" aria-label="Loading watchlist"><span /><span /><span /><span /><span /></div>}
      {data && data.rows.length === 0 && (
        <Card title="Instruments" meta="0 on the watchlist">
          <WatchlistAdd
            symbol={symbol}
            busy={actionBusy}
            demo={DEMO}
            error={actionError}
            onSymbol={setSymbol}
            onSubmit={async (event) => {
              event.preventDefault()
              if (!symbol.trim()) return
              setActionBusy(true)
              setActionError(null)
              try {
                await addWatchlist(symbol.trim().toUpperCase(), ['1d', '60m', '15m'])
                setSymbol('')
                reload()
              } catch (caught) {
                setActionError(caught instanceof Error ? caught.message : 'Could not add instrument.')
              } finally {
                setActionBusy(false)
              }
            }}
          />
          <Note>The watchlist is empty.</Note>
        </Card>
      )}
      {data && data.rows.length > 0 && (
        <Card title="Instruments" meta={`${data.rows.length} on the watchlist`}>
          <form className="watchlist-tools" onSubmit={async (event) => {
            event.preventDefault()
            if (!symbol.trim()) return
            setActionBusy(true)
            setActionError(null)
            try {
              await addWatchlist(symbol.trim().toUpperCase(), ['1d', '60m', '15m'])
              setSymbol('')
              reload()
            } catch (caught) {
              setActionError(caught instanceof Error ? caught.message : 'Could not add instrument.')
            } finally {
              setActionBusy(false)
            }
          }}>
            <label>
              <span className="sr-only">Symbol to add</span>
              <input value={symbol} onChange={(event) => setSymbol(event.target.value)} placeholder="Add symbol, e.g. NIFTY" disabled={DEMO || actionBusy} />
            </label>
            <button type="submit" disabled={DEMO || actionBusy || !symbol.trim()}>Add</button>
          </form>
          {DEMO && <p className="watchlist-note">Watchlist changes are disabled in demo mode.</p>}
          {actionError && <div className="stale-inline">{actionError}</div>}
          <div className="table-tools">
            <label className="search-field">
              <span className="sr-only">Search instruments</span>
              <input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search symbol or pattern" />
            </label>
            <div className="seg direction-filter" role="group" aria-label="Filter by signal">
              {(['all', 'bullish', 'bearish', 'neutral'] as DirectionFilter[]).map((value) => (
                <button key={value} type="button" className={direction === value ? 'active' : ''} aria-pressed={direction === value} onClick={() => setDirection(value)}>
                  {value === 'all' ? 'All' : value[0].toUpperCase() + value.slice(1)}
                </button>
              ))}
            </div>
          </div>
          <InstrumentTable
            rows={filterSortRows(data.rows, search, direction, sortKey, ascending)}
            sortKey={sortKey}
            sortAscending={ascending}
            onRemove={async (rowSymbol) => {
              setActionBusy(true)
              setActionError(null)
              try {
                await removeWatchlist(rowSymbol)
                reload()
              } catch (caught) {
                setActionError(caught instanceof Error ? caught.message : 'Could not remove instrument.')
              } finally {
                setActionBusy(false)
              }
            }}
            removeDisabled={DEMO || actionBusy}
            onSort={(key) => {
              if (sortKey === key) setAscending((value) => !value)
              else {
                setSortKey(key)
                setAscending(true)
              }
            }}
          />
        </Card>
      )}
    </>
  )
}

function WatchlistAdd({
  symbol,
  busy,
  demo,
  error,
  onSymbol,
  onSubmit,
}: {
  symbol: string
  busy: boolean
  demo: boolean
  error: string | null
  onSymbol: (value: string) => void
  onSubmit: (event: FormEvent<HTMLFormElement>) => void | Promise<void>
}) {
  return (
    <>
      <form className="watchlist-tools" onSubmit={onSubmit}>
        <label>
          <span className="sr-only">Symbol to add</span>
          <input value={symbol} onChange={(event) => onSymbol(event.target.value)} placeholder="Add symbol, e.g. NIFTY" disabled={demo || busy} />
        </label>
        <button type="submit" disabled={demo || busy || !symbol.trim()}>Add</button>
      </form>
      {demo && <p className="watchlist-note">Watchlist changes are disabled in demo mode.</p>}
      {error && <div className="stale-inline">{error}</div>}
    </>
  )
}

function filterSortRows(
  rows: InstrumentRow[],
  search: string,
  direction: DirectionFilter,
  sortKey: SortKey,
  ascending: boolean,
): InstrumentRow[] {
  const needle = search.trim().toLowerCase()
  const filtered = rows.filter((row) => {
    const matchesSearch = !needle || row.symbol.toLowerCase().includes(needle) || (row.pattern ?? '').toLowerCase().includes(needle)
    const matchesDirection = direction === 'all' || row.direction === direction
    return matchesSearch && matchesDirection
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
