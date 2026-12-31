import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { get } from '../api/client.ts'
import type { DataStatusOut } from '../api/types.ts'
import { DEMO } from '../demo.ts'
import { LiveContext, type LiveState } from './context.ts'
import { bumpVersions, eventKind, healthFromError, healthFromStatus, LIVE_KINDS, type LiveKind } from './status.ts'

const FLUSH_MS = 1000
const MAX_RETRY_MS = 30_000
const STATUS_POLL_MS = 30_000

export function LiveProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<Omit<LiveState, 'recheck'>>({
    status: DEMO ? 'live' : 'connecting',
    lastEventAt: null,
    version: 0,
    versions: { candle: 0, pattern: 0, alert: 0 },
    resync: 0,
    health: DEMO ? { kind: 'demo' } : { kind: 'checking' },
  })
  const [check, setCheck] = useState(0)
  const recheck = useCallback(() => setCheck((n) => n + 1), [])

  useEffect(() => {
    if (DEMO) return
    let active = true
    get<DataStatusOut>('/data-health/status').then(
      (status) => { if (active) setState((s) => ({ ...s, health: healthFromStatus(status) })) },
      (error: unknown) => { if (active) setState((s) => ({ ...s, health: healthFromError(error) })) },
    )
    const timer = setTimeout(recheck, STATUS_POLL_MS)
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [check, recheck])

  useEffect(() => {
    window.addEventListener('tradingagents:refresh', recheck)
    return () => window.removeEventListener('tradingagents:refresh', recheck)
  }, [recheck])

  useEffect(() => {
    if (DEMO) return
    let socket: WebSocket | null = null
    let closed = false
    let opened = false
    let attempts = 0
    let retryTimer: ReturnType<typeof setTimeout> | undefined
    let flushTimer: ReturnType<typeof setTimeout> | undefined
    const pending = new Set<LiveKind>()

    const flush = () => {
      flushTimer = undefined
      const kinds = [...pending]
      pending.clear()
      setState((s) => ({ ...s, lastEventAt: Date.now(), version: s.version + 1, versions: bumpVersions(s.versions, kinds) }))
    }

    const connect = () => {
      const scheme = window.location.protocol === 'https:' ? 'wss' : 'ws'
      socket = new WebSocket(`${scheme}://${window.location.host}/api/v1/live`)
      socket.onopen = () => {
        attempts = 0
        const reconnect = opened
        opened = true
        // Events sent while the socket was down are not replayed, so a reconnect re-reads everything over REST.
        setState((s) => (reconnect
          ? { ...s, status: 'live', version: s.version + 1, versions: bumpVersions(s.versions, LIVE_KINDS), resync: s.resync + 1 }
          : { ...s, status: 'live' }))
        if (reconnect) recheck()
      }
      socket.onmessage = (message) => {
        const kind = eventKind(message.data)
        if (!kind) return
        pending.add(kind)
        // Trailing throttle: a steady stream still refreshes once a second instead of postponing forever.
        flushTimer ??= setTimeout(flush, FLUSH_MS)
      }
      socket.onclose = () => {
        if (closed) return
        setState((s) => ({ ...s, status: 'offline' }))
        retryTimer = setTimeout(connect, Math.min(MAX_RETRY_MS, 1000 * 2 ** attempts))
        attempts += 1
      }
    }

    connect()
    return () => {
      closed = true
      clearTimeout(retryTimer)
      clearTimeout(flushTimer)
      socket?.close()
    }
  }, [recheck])

  return <LiveContext value={{ ...state, recheck }}>{children}</LiveContext>
}
