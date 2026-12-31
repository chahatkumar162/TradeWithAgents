import { useEffect, useRef, useState } from 'react'
import { NavLink, Outlet } from 'react-router'
import { useClock } from '../hooks/useClock.ts'
import { fmtClock, fmtWhen, marketOpen, titleCase } from '../lib/format.ts'
import { useLive } from '../live/context.ts'
import { blockingMessage, captureJob, healthLabel, type DataHealth } from '../live/status.ts'
import { DEMO } from '../demo.ts'
import { get } from '../api/client.ts'
import { loadWatchlist } from '../data/real.ts'
import { sampleOverview } from '../data/sample.ts'
import type { AlertOut, PatternEventsOut } from '../api/types.ts'

const NAV = [
  { to: '/', label: 'Overview', end: true },
  { to: '/instruments', label: 'Instruments', end: false },
  { to: '/derivatives', label: 'Derivatives', end: false },
  { to: '/alerts', label: 'Alerts', end: false },
  { to: '/scoreboard', label: 'Scoreboard', end: false },
  { to: '/agents', label: 'Agents', end: false },
]

const FEED_TEXT = { live: 'Connected', offline: 'Disconnected, retrying', connecting: 'Connecting' } as const

function captureText(health: DataHealth): { text: string; title?: string } {
  if (health.kind === 'demo') return { text: 'Not in demo' }
  if (health.kind !== 'ok') return { text: 'Unknown' }
  const job = captureJob(health.jobs)
  if (!job) return { text: 'None in 7 days' }
  return {
    text: `${job.provider}: ${titleCase(job.last_status)}${job.last_error_code ? ` (${job.last_error_code})` : ''}`,
    title: job.last_success_at ? `Last success ${fmtWhen(job.last_success_at)} IST` : 'No success in 7 days',
  }
}

export function Layout() {
  const now = useClock()
  const { status, versions, resync, health } = useLive()
  const open = health.kind === 'ok' && health.marketOpen != null ? health.marketOpen : marketOpen(now)
  const label = healthLabel(health, status, now)
  const blocked = blockingMessage(health)
  const capture = captureText(health)
  const [alerts, setAlerts] = useState(DEMO ? sampleOverview.alerts.length : 0)
  const [signals, setSignals] = useState(DEMO ? sampleOverview.rows.filter((row) => row.direction).length : 0)
  const [lastRefreshAt, setLastRefreshAt] = useState<Date | null>(null)
  const header = useRef<HTMLElement>(null)

  useEffect(() => {
    // Sticky page strips sit just below the top bar, whose height changes as the nav wraps.
    const node = header.current
    if (!node) return
    const measure = () => document.documentElement.style.setProperty('--topbar-h', `${node.offsetHeight}px`)
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(node)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    let active = true
    if (DEMO) return () => { active = false }
    const load = async () => {
      const [watch, alertResult] = await Promise.all([
        loadWatchlist(),
        get<{ items: AlertOut[] }>('/alerts', { status: 'open', limit: 100 }),
      ])
      const patternResults = await Promise.all(watch.map(async ({ symbol }) => {
        try {
          const result = await get<PatternEventsOut>(`/instruments/${encodeURIComponent(symbol)}/patterns`, { timeframe: '1d', active: true, limit: 1, provider: 'yfinance' })
          return result.events.length
        } catch {
          return 0
        }
      }))
      if (active) {
        setAlerts(alertResult.items.length)
        setSignals(patternResults.filter((count) => count > 0).length)
        setLastRefreshAt(new Date())
      }
    }
    load().catch(() => undefined)
    return () => { active = false }
  }, [versions.pattern, versions.alert, resync])

  const refresh = () => window.dispatchEvent(new CustomEvent('tradingagents:refresh'))
  return (
    <div className="app">
      <header className="topbar" ref={header}>
        <div className="topbar-inner">
          <NavLink to="/" className="brand">
            <span className="brand-mark" aria-hidden="true" />
            India F&amp;O
          </NavLink>
          <nav className="nav" aria-label="Main">
            {NAV.map((item) => (
              <NavLink key={item.to} to={item.to} end={item.end}>
                {item.label}
              </NavLink>
            ))}
          </nav>
          <details className="health-menu">
            <summary>
              <span className={`health-dot ${open ? 'open' : ''}`} />
              <span className="health-main">{open ? 'Market open' : 'Market closed'}</span>
              <span className={`health-feed health-${label.tone}`} title={label.detail}>{label.text}</span>
              <span className="health-caret" aria-hidden="true">⌄</span>
            </summary>
            <div className="health-panel">
              <div><span>Market</span><strong>{open ? 'Open · 09:15–15:30' : 'Closed'}</strong></div>
              <div><span>Data</span><strong title={label.detail}>{label.text}</strong></div>
              <div><span>Live updates</span><strong>{DEMO ? 'Off in demo' : FEED_TEXT[status]}</strong></div>
              <div><span>F&amp;O capture</span><strong title={capture.title}>{capture.text}</strong></div>
              <div><span>Active signals</span><strong>{signals}</strong></div>
              <div><span>Open alerts</span><strong>{alerts}</strong></div>
              <div><span>Last refresh</span><strong>{lastRefreshAt ? `${fmtClock(lastRefreshAt)} IST` : 'Not yet'}</strong></div>
              <button type="button" onClick={refresh}>Refresh</button>
            </div>
          </details>
        </div>
      </header>
      <main className="page">
        {blocked && (
          <div className="system-banner" role="alert">
            <span><strong>{label.text}.</strong> {blocked} Stored data cannot load until it is back; checking again every 30 seconds.</span>
            <button type="button" onClick={refresh}>Retry now</button>
          </div>
        )}
        <Outlet />
      </main>
    </div>
  )
}
