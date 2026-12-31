import type { FnoParticipantsOut, MonitorChangeOut, BucketLineOut, FnoAnalysisOut } from '../api/types.ts'
import { Card, Note } from '../components/ui.tsx'
import { dash, fmtOi, fmtOiSigned, fmtPct, fmtRatio, fmtSigned, fmtStrike, fmtWhen, tone } from '../lib/format.ts'
import { FreshnessChip, Unavailable } from './shared.tsx'

function MonitorCard({ change }: { change: MonitorChangeOut }) {
  if (change.status !== 'ok') {
    return (
      <div className="fno-monitor-card">
        <h3>Last {change.minutes} min</h3>
        <Unavailable reason="No stored capture close enough to that time." />
      </div>
    )
  }
  return (
    <div className="fno-monitor-card">
      <h3>Last {change.minutes} min <span className="muted">({change.actual_minutes?.toFixed(1)} min actual)</span></h3>
      <dl className="fno-dl">
        <div><dt>Spot</dt><dd className={`tone-${tone(change.spot_change_pct)}`}>{fmtPct(change.spot_change_pct)}</dd></div>
        <div><dt>Call OI</dt><dd className={`tone-${tone(change.ce_oi_change)}`}>{fmtOiSigned(change.ce_oi_change)}</dd></div>
        <div><dt>Put OI</dt><dd className={`tone-${tone(change.pe_oi_change)}`}>{fmtOiSigned(change.pe_oi_change)}</dd></div>
        <div><dt>PCR</dt><dd>{fmtRatio(change.pcr_before)} to {fmtRatio(change.pcr_after)}</dd></div>
        <div><dt>ATM IV</dt><dd>{change.atm_iv_change == null ? dash : `${fmtSigned(change.atm_iv_change, 2)} pts`}</dd></div>
        <div><dt>Support</dt><dd>{fmtStrike(change.support_before)} to {fmtStrike(change.support_after)}</dd></div>
        <div><dt>Resistance</dt><dd>{fmtStrike(change.resistance_before)} to {fmtStrike(change.resistance_after)}</dd></div>
      </dl>
      {change.facts.length > 0 && (
        <ul className="fno-facts">
          {change.facts.map((fact) => <li key={fact}>{fact}</li>)}
        </ul>
      )}
      {change.after_at && <p className="muted fno-stamp">{change.before_at ? fmtWhen(change.before_at) : dash} to {fmtWhen(change.after_at)} IST</p>}
    </div>
  )
}

export function MonitorPanel({ monitor }: { monitor: FnoAnalysisOut['monitor'] }) {
  return (
    <Card title="Live change monitor" meta={<FreshnessChip meta={monitor.meta} />}>
      {!monitor.available ? (
        <Unavailable reason={monitor.reason} />
      ) : (
        <div className="fno-monitor">
          {monitor.windows.map((change) => <MonitorCard key={change.minutes} change={change} />)}
        </div>
      )}
      <Note>Each window compares the latest capture with the one nearest to that many minutes earlier. A window with no capture close enough shows nothing; nothing is interpolated.</Note>
    </Card>
  )
}

function stanceText(line: BucketLineOut): string {
  if (line.net_pct == null) return dash
  return `${line.stance.replaceAll('_', ' ')} (${fmtSigned(line.net_pct, 0)}%)`
}

export function ParticipantsPanel({ data, onSync, syncing, syncError }: { data: FnoParticipantsOut; onSync: () => void; syncing: boolean; syncError: string | null }) {
  const view = data.view
  const meta = (
    <span className="fno-participant-head">
      {view?.trade_date ?? ''}
      <FreshnessChip meta={data.meta} />
      <button type="button" className="refresh-button" onClick={onSync} disabled={syncing}>
        {syncing ? 'Syncing official NSE…' : 'Sync from NSE'}
      </button>
    </span>
  )
  if (!data.available || !view) {
    return (
      <Card title="Participants: FII, DII, Pro, Client" meta={meta}>
        {syncError && <p className="fno-sync-error" role="alert">{syncError}</p>}
        <Unavailable reason={data.reason} />
      </Card>
    )
  }
  const label = view.scope === 'index' ? 'Index futures' : 'Stock futures'
  return (
    <Card title="Participants: FII, DII, Pro, Client" meta={meta}>
      {syncError && <p className="fno-sync-error" role="alert">{syncError}</p>}
      {data.scope_note && <Note>{data.scope_note}</Note>}
      <div className="table-scroll">
        <table className="tbl fno-participants">
          <thead>
            <tr>
              <th>Participant</th>
              <th>{label} long / short</th>
              <th>Net</th>
              <th>Stance</th>
              <th>Day action</th>
              <th title="(call long - call short) - (put long - put short), over all four positions">Option stance</th>
              <th>Cash net (Rs cr)</th>
            </tr>
          </thead>
          <tbody>
            {view.categories.map((c) => (
              <tr key={c.category}>
                <td><strong>{c.category}</strong></td>
                <td>{fmtOi(c.future.long)} / {fmtOi(c.future.short)}</td>
                <td className={`num tone-${tone(c.future.net)}`}>{fmtOiSigned(c.future.net)} <span className="muted">{c.future.d_net == null ? '' : `(${fmtOiSigned(c.future.d_net)} d/d)`}</span></td>
                <td>{stanceText(c.future)}</td>
                <td>{c.future.action ?? dash}</td>
                <td className={`num tone-${tone(c.option_stance)}`}>{c.option_stance == null ? dash : fmtSigned(c.option_stance, 2)}</td>
                <td className={`num tone-${tone(c.cash?.net_value_cr)}`}>{c.cash ? fmtSigned(c.cash.net_value_cr, 0) : dash}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="fno-participant-foot">
        <div>
          <h3>FII score</h3>
          <p>{view.fii_score == null ? 'Data unavailable' : `${fmtSigned(view.fii_score, 2)} (from -1 bearish to +1 bullish)`}</p>
          <p className="muted">{Object.entries(view.fii_parts).map(([k, v]) => `${k} ${fmtSigned(v, 2)}`).join(' \u00B7 ')}</p>
        </div>
        <div>
          <h3>Divergences</h3>
          {view.divergences.length === 0 ? <p className="muted">None flagged.</p> : (
            <ul className="fno-facts">{view.divergences.map((d) => <li key={d.kind + d.text}>{d.text}</li>)}</ul>
          )}
        </div>
      </div>
      {data.cash_meta.freshness === 'unavailable' && <Note>Cash activity: {data.cash_meta.note}.</Note>}
      <Note>End-of-day, aggregate figures. They show positions, not who holds them or why they changed. Client and Pro are exchange categories. {view.previous_date ? `Changes are against ${view.previous_date}.` : 'No earlier day is stored, so day changes are unavailable.'}</Note>
    </Card>
  )
}
