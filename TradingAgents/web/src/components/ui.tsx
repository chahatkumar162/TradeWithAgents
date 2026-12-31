import { useEffect, useRef, useState, type ReactNode } from 'react'
import { ApiError } from '../api/client.ts'
import { fmtPct, tone } from '../lib/format.ts'
import { useLive } from '../live/context.ts'
import { blockingMessage, healthFromError } from '../live/status.ts'
import type { Direction } from '../model.ts'

export function Card({
  title,
  meta,
  children,
  className = '',
}: {
  title: string
  meta?: ReactNode
  children: ReactNode
  className?: string
}) {
  return (
    <section className={`card ${className}`}>
      <header className="card-head">
        <h2>{title}</h2>
        {meta != null && <div className="card-meta">{meta}</div>}
      </header>
      {children}
    </section>
  )
}

export function Chip({ tone = 'grey', dot = true, children }: { tone?: 'green' | 'amber' | 'red' | 'grey'; dot?: boolean; children: ReactNode }) {
  return (
    <span className={`chip chip-${tone}`}>
      {dot && <i className="dot" />}
      {children}
    </span>
  )
}

export const SampleBadge = ({ label = 'Sample data' }: { label?: string }) => <Chip tone="amber">{label}</Chip>

const DIRECTION_LABEL: Record<Direction, string> = { bullish: 'Bullish', bearish: 'Bearish', neutral: 'Neutral' }

export function DirectionTag({ direction, dot = false }: { direction: Direction | null; dot?: boolean }) {
  if (!direction) return <span className="dir dir-none">{'\u2014'}</span>
  return (
    <span className={`dir dir-${direction}`}>
      {dot && <i className="dot" />}
      {DIRECTION_LABEL[direction]}
    </span>
  )
}

/** A signed figure with its colour and a ▲/▼ shape, so the direction does not rest on colour alone. */
export function Trend({ value, children }: { value: number | null | undefined; children: ReactNode }) {
  const t = tone(value)
  return (
    <span className={`tone-${t}`}>
      {t !== 'flat' && <span className="trend-arrow" aria-hidden="true">{t === 'up' ? '\u25B2' : '\u25BC'}</span>}
      {children}
    </span>
  )
}

export function Change({ value }: { value: number | null | undefined }) {
  return <Trend value={value}>{fmtPct(value)}</Trend>
}

/** A horizontally scrollable region that shades the edge where more columns are hidden. */
export function ScrollArea({ label, children }: { label: string; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null)
  const [edges, setEdges] = useState({ left: false, right: false })

  useEffect(() => {
    const node = ref.current
    if (!node) return
    const update = () => {
      const left = node.scrollLeft > 1
      const right = node.scrollLeft + node.clientWidth < node.scrollWidth - 1
      setEdges((previous) => (previous.left === left && previous.right === right ? previous : { left, right }))
    }
    update()
    node.addEventListener('scroll', update, { passive: true })
    const observer = new ResizeObserver(update)
    observer.observe(node)
    if (node.firstElementChild) observer.observe(node.firstElementChild)
    return () => {
      node.removeEventListener('scroll', update)
      observer.disconnect()
    }
  }, [])

  return (
    <div className={`scroll-shadow${edges.left ? ' more-left' : ''}${edges.right ? ' more-right' : ''}`}>
      <div ref={ref} className="table-scroll" role="region" aria-label={label} tabIndex={0}>
        {children}
      </div>
    </div>
  )
}

export function Kpi({ label, value, sub }: { label: string; value: string; sub: string }) {
  return (
    <div className="kpi">
      <span className="kpi-label">{label}</span>
      <strong className="kpi-value">{value}</strong>
      <span className="kpi-sub">{sub}</span>
    </div>
  )
}

export function Segmented<T extends string>({
  options,
  value,
  onChange,
  label,
}: {
  options: { value: T; label: string }[]
  value: T
  onChange: (value: T) => void
  label: string
}) {
  return (
    <div className="seg" role="group" aria-label={label}>
      {options.map((o) => (
        <button key={o.value} type="button" className={o.value === value ? 'active' : ''} aria-pressed={o.value === value} onClick={() => onChange(o.value)}>
          {o.label}
        </button>
      ))}
    </div>
  )
}

export function Note({ children }: { children: ReactNode }) {
  return <p className="note">{children}</p>
}

export function ErrorNote({ error, onRetry }: { error: Error; onRetry?: () => void }) {
  const { health } = useLive()
  // The layout's banner already reports an outage once; repeating it in every section only adds noise.
  if (blockingMessage(health) && blockingMessage(healthFromError(error))) {
    return <p className="note muted">Waiting for the connection to return.</p>
  }
  const hint = error instanceof ApiError && error.status === 401 ? ' Check TRADINGAGENTS_API_KEY in the .env file the web server reads.' : ''
  return (
    <div className="note note-error" role="alert">
      <span>
        {error.message}
        {hint}
      </span>
      {onRetry && (
        <button type="button" className="link-button" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  )
}
