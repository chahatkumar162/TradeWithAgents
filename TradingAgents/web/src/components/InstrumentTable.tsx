import { Link } from 'react-router'
import { dash, fmtPrice, fmtRatio } from '../lib/format.ts'
import type { InstrumentRow } from '../model.ts'
import { Change, DirectionTag } from './ui.tsx'

const href = (symbol: string) => `/instruments/${encodeURIComponent(symbol)}`

export function InstrumentTable({
  rows,
  sortKey,
  sortAscending,
  onSort,
  onRemove,
  removeDisabled,
}: {
  rows: InstrumentRow[]
  sortKey?: 'symbol' | 'ltp' | 'changePct' | 'pcr' | 'oiChange'
  sortAscending?: boolean
  onSort?: (key: 'symbol' | 'ltp' | 'changePct' | 'pcr' | 'oiChange') => void
  onRemove?: (symbol: string) => void
  removeDisabled?: boolean
}) {
  return (
    <>
      <div className="table-scroll only-wide">
        <table className="tbl">
          <thead>
            <tr>
              <th><button type="button" className="sort-head" onClick={() => onSort?.('symbol')}>Symbol {sortKey === 'symbol' ? (sortAscending ? '\u25B2' : '\u25BC') : ''}</button></th>
              <th className="num"><button type="button" className="sort-head" onClick={() => onSort?.('ltp')}>LTP {sortKey === 'ltp' ? (sortAscending ? '\u25B2' : '\u25BC') : ''}</button></th>
              <th className="num"><button type="button" className="sort-head" onClick={() => onSort?.('changePct')}>Chg % {sortKey === 'changePct' ? (sortAscending ? '\u25B2' : '\u25BC') : ''}</button></th>
              <th>Signal</th>
              <th className="num"><button type="button" className="sort-head" onClick={() => onSort?.('oiChange')}>OI chg {sortKey === 'oiChange' ? (sortAscending ? '\u25B2' : '\u25BC') : ''}</button></th>
              <th className="num"><button type="button" className="sort-head" onClick={() => onSort?.('pcr')}>PCR {sortKey === 'pcr' ? (sortAscending ? '\u25B2' : '\u25BC') : ''}</button></th>
              <th>Pattern</th>
              {onRemove && <th className="num">Action</th>}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.symbol}>
                <td className="sym">
                  <Link to={href(r.symbol)}>{r.symbol}</Link>
                </td>
                <td className="num">{fmtPrice(r.ltp)}</td>
                <td className="num">
                  <Change value={r.changePct} />
                </td>
                <td>
                  <DirectionTag direction={r.direction} />
                </td>
                <td className="num"><Change value={r.oi?.oiChangePct} /></td>
                <td className="num">{fmtRatio(r.pcr)}</td>
                <td className="muted">{r.pattern ?? dash}</td>
                {onRemove && <td className="num"><button type="button" className="remove-button" disabled={removeDisabled} onClick={() => onRemove(r.symbol)}>Remove</button></td>}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ul className="rows only-narrow">
        {rows.map((r) => (
          <li key={r.symbol}>
            <Link to={href(r.symbol)} className="row">
              <span className="row-main">
                <strong>{r.symbol}</strong>
                <span className="row-sub">
                  <DirectionTag direction={r.direction} /> <span className="muted">{r.pattern ?? ''}</span>
                </span>
              </span>
              <span className="row-end">
                <strong>{fmtPrice(r.ltp)}</strong>
                <Change value={r.changePct} />
                {onRemove && <button type="button" className="remove-button" disabled={removeDisabled} onClick={(event) => { event.preventDefault(); event.stopPropagation(); onRemove(r.symbol) }}>Remove</button>}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </>
  )
}
