// What the header and banner say about the system, from /data-health/status and the live socket. Pure: no React.
import { ApiError } from '../api/client.ts'
import type { DataStatusOut, JobStatusOut } from '../api/types.ts'
import { fmtWhen } from '../lib/format.ts'

export type FeedStatus = 'connecting' | 'live' | 'offline'
export type LiveKind = 'candle' | 'pattern' | 'alert'
export type Versions = Record<LiveKind, number>
export type HealthTone = 'green' | 'amber' | 'red' | 'grey'

export const LIVE_KINDS: readonly LiveKind[] = ['candle', 'pattern', 'alert']

export type DataHealth =
  | { kind: 'demo' }
  | { kind: 'checking' }
  | {
      kind: 'ok'
      state: DataStatusOut['state']
      marketOpen: boolean | null
      ageSeconds: number | null
      latestAt: string | null
      jobs: JobStatusOut[]
    }
  | { kind: 'api_offline' | 'db_down' | 'db_migrating' | 'unknown_error'; message: string }

export function healthFromStatus(status: DataStatusOut): DataHealth {
  return {
    kind: 'ok',
    state: status.state,
    marketOpen: status.market_open,
    ageSeconds: status.age_seconds,
    latestAt: status.latest_capture_at,
    jobs: status.jobs,
  }
}

/** What a failed status request says: the API down, the database down or migrating, or something else. */
export function healthFromError(error: unknown): DataHealth {
  if (error instanceof ApiError) {
    if (error.code === 'database_unavailable') return { kind: 'db_down', message: 'The database is unavailable.' }
    if (error.code === 'database_not_ready') return { kind: 'db_migrating', message: error.message }
    // The dev proxy answers with a bare 5xx, not the API's error shape, when the API process is down.
    if (error.status === 0 || (error.status >= 500 && error.code === 'http_error')) {
      return { kind: 'api_offline', message: 'The API cannot be reached.' }
    }
    return { kind: 'unknown_error', message: error.message }
  }
  return { kind: 'unknown_error', message: error instanceof Error ? error.message : 'The status check failed.' }
}

/** The message for a state in which no stored data can load, or null. */
export function blockingMessage(health: DataHealth): string | null {
  return health.kind === 'api_offline' || health.kind === 'db_down' || health.kind === 'db_migrating'
    ? health.message
    : null
}

export function fmtAge(seconds: number): string {
  if (seconds < 60) return `${Math.max(0, Math.round(seconds))}s`
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes}m`
  const hours = Math.floor(minutes / 60)
  return hours < 48 ? `${hours}h ${minutes % 60}m` : `${Math.floor(hours / 24)}d`
}

export function healthLabel(health: DataHealth, feed: FeedStatus, now = new Date()): { text: string; tone: HealthTone; detail: string } {
  switch (health.kind) {
    case 'demo':
      return { text: 'Demo data', tone: 'amber', detail: 'Sample data for layout review. Nothing here is live.' }
    case 'checking':
      return { text: 'Checking data', tone: 'grey', detail: 'Reading the data status.' }
    case 'api_offline':
      return { text: 'API offline', tone: 'red', detail: health.message }
    case 'db_down':
      return { text: 'Database down', tone: 'red', detail: health.message }
    case 'db_migrating':
      return { text: 'Database migrating', tone: 'amber', detail: health.message }
    case 'unknown_error':
      return { text: 'Status unknown', tone: 'amber', detail: health.message }
  }
  const age = health.ageSeconds == null ? null : fmtAge(health.ageSeconds)
  switch (health.state) {
    case 'live':
      if (feed === 'live') return { text: 'Live', tone: 'green', detail: `The newest capture is ${age} old.` }
      if (feed === 'connecting') return { text: 'Connecting', tone: 'grey', detail: 'Opening the live connection.' }
      return { text: 'Updates paused', tone: 'amber', detail: `Data is ${age} old, but the live connection is down; screens refresh when it returns.` }
    case 'delayed':
      return { text: `Delayed ${age}`, tone: 'amber', detail: 'The market is open and the newest option-chain or futures capture is older than 5 minutes.' }
    case 'no_data':
      return { text: 'No intraday data', tone: 'amber', detail: 'The market is open and no option-chain or futures capture succeeded in the last 7 days.' }
    case 'closed':
      return health.latestAt
        ? { text: `Data ${fmtWhen(health.latestAt, now)}`, tone: 'grey', detail: 'The market is closed. This is the newest capture.' }
        : { text: 'No captures yet', tone: 'grey', detail: 'The market is closed and no capture succeeded in the last 7 days.' }
    case 'unknown':
      return { text: 'Calendar unavailable', tone: 'amber', detail: 'The trading calendar does not cover today, so freshness cannot be judged.' }
  }
}

/** The F&O capture job tried most recently, across providers. */
export function captureJob(jobs: JobStatusOut[]): JobStatusOut | null {
  return jobs
    .filter((job) => job.dataset === 'fno_capture')
    .reduce<JobStatusOut | null>((best, job) => (best && best.last_attempt_at >= job.last_attempt_at ? best : job), null)
}

/** The kind of one live message, or null for anything else. */
export function eventKind(data: unknown): LiveKind | null {
  if (typeof data !== 'string') return null
  try {
    const kind = (JSON.parse(data) as { kind?: unknown } | null)?.kind
    return LIVE_KINDS.find((known) => known === kind) ?? null
  } catch {
    return null
  }
}

export function bumpVersions(versions: Versions, kinds: Iterable<LiveKind>): Versions {
  const next = { ...versions }
  for (const kind of new Set(kinds)) next[kind] += 1
  return next
}
