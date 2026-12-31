import type { FnoVerdictOut, HealthRowOut, VerdictComponentOut } from '../api/types.ts'
import { Card, Chip, Note } from '../components/ui.tsx'
import { fmtWhen, titleCase } from '../lib/format.ts'
import { FreshnessText } from './shared.tsx'

const TONE: Record<FnoVerdictOut['bias'], string> = {
  bullish: 'up',
  bearish: 'down',
  neutral: 'flat',
  conflicting: 'flat',
  unavailable: 'flat',
}

function ContributionBar({ value }: { value: number | null }) {
  if (value == null) return <span className="muted">{'\u2014'}</span>
  const width = Math.min(50, Math.abs(value) / 2)
  return (
    <span className="fno-contrib" aria-label={`${value > 0 ? '+' : ''}${value.toFixed(0)} points`}>
      <i className="fno-contrib-zero" />
      <i className={`fno-contrib-bar ${value >= 0 ? 'up' : 'down'}`} style={value >= 0 ? { left: '50%', width: `${width}%` } : { right: '50%', width: `${width}%` }} />
    </span>
  )
}

function Drivers({ title, items, tone }: { title: string; items: VerdictComponentOut[]; tone: 'up' | 'down' }) {
  return (
    <div className="fno-drivers">
      <h3>{title}</h3>
      {items.length === 0 ? (
        <p className="muted">None of size.</p>
      ) : (
        <ul>
          {items.map((item) => (
            <li key={item.key}>
              <strong className={`tone-${tone}`}>{item.label}</strong>
              <span className="muted">{item.detail || 'No detail'}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

export function VerdictPanel({ verdict, sample }: { verdict: FnoVerdictOut; sample: boolean }) {
  const score = verdict.score
  const position = score == null ? 50 : (score + 100) / 2
  return (
    <Card title="Derivatives verdict" meta={sample ? <Chip tone="amber">Sample data</Chip> : `Rule-based, not advice`} className="fno-verdict">
      <div className="fno-verdict-top">
        <div className={`fno-verdict-main tone-${TONE[verdict.bias]}`}>
          <strong>{titleCase(verdict.label)}</strong>
          <span>{score == null ? 'No score' : `${score > 0 ? '+' : ''}${score.toFixed(0)} / 100`}</span>
        </div>
        <div className="fno-verdict-meta">
          <div><span>Confidence</span><strong>{titleCase(verdict.confidence)}</strong></div>
          <div><span>Inputs available</span><strong>{verdict.coverage_pct.toFixed(0)}%</strong></div>
        </div>
      </div>
      <div className="fno-scale" role="img" aria-label={score == null ? 'No score' : `Verdict score ${score.toFixed(0)} on a scale of minus 100 to plus 100`}>
        <span className="sentiment-zero" />
        {score != null && <span className="sentiment-marker" style={{ left: `${position}%` }} />}
      </div>
      <div className="sentiment-scale-labels"><span>-100 Bearish</span><span>0</span><span>+100 Bullish</span></div>
      <p className="fno-summary">{verdict.summary}</p>
      {verdict.conflicts.map((text) => <p key={text} className="fno-conflict">{text}</p>)}
      <div className="fno-verdict-grid">
        <div className="table-scroll">
          <table className="tbl fno-components">
            <thead>
              <tr><th>Input</th><th>Weight</th><th>Reading</th><th>Contribution</th><th>Data</th></tr>
            </thead>
            <tbody>
              {verdict.components.map((c) => (
                <tr key={c.key}>
                  <td>{c.label}</td>
                  <td className="num">{c.weight.toFixed(0)}</td>
                  <td className="fno-reading" title={c.detail}>{c.score == null ? <span className="muted">Data unavailable</span> : c.detail || `${(c.score * 100).toFixed(0)}`}</td>
                  <td><ContributionBar value={c.contribution} /></td>
                  <td><FreshnessText value={c.freshness} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="fno-drivers-wrap">
          <Drivers title="Bullish drivers" items={verdict.bullish_drivers} tone="up" />
          <Drivers title="Bearish drivers" items={verdict.bearish_drivers} tone="down" />
        </div>
      </div>
      {verdict.watch.length > 0 && (
        <ul className="fno-watch" aria-label="What would change this">
          {verdict.watch.map((text) => <li key={text}>{text}</li>)}
        </ul>
      )}
    </Card>
  )
}

export function HealthPanel({ rows }: { rows: HealthRowOut[] }) {
  return (
    <Card title="Data health" meta="Every figure on this page comes from one of these">
      <div className="table-scroll">
        <table className="tbl">
          <thead>
            <tr><th>Dataset</th><th>Status</th><th>Source</th><th>As of</th><th>Note</th></tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.name}>
                <td>{row.name}</td>
                <td><FreshnessText value={row.freshness} /></td>
                <td>{row.source ?? '\u2014'}</td>
                <td>{row.as_of ? (row.as_of.includes('T') ? `${fmtWhen(row.as_of)} IST` : row.as_of) : '\u2014'}</td>
                <td className="fno-note-cell">{row.note || '\u2014'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Note>Live means received within two minutes while the market is open. End of day means the latest completed session. Stale data is left out of the verdict.</Note>
    </Card>
  )
}
