import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ApiError } from '../src/api/client.ts'
import type { DataStatusOut } from '../src/api/types.ts'
import {
  blockingMessage,
  bumpVersions,
  captureJob,
  eventKind,
  fmtAge,
  healthFromError,
  healthFromStatus,
  healthLabel,
  type DataHealth,
} from '../src/live/status.ts'

const NOW = new Date('2026-12-04T05:00:00Z') // Friday 10:30 IST

function status(state: DataStatusOut['state'], age: number | null): DataHealth {
  return healthFromStatus({
    checked_at: NOW.toISOString(),
    market_open: state !== 'closed',
    state,
    latest_capture_at: age == null ? null : new Date(NOW.getTime() - age * 1000).toISOString(),
    age_seconds: age,
    stale_after_seconds: 300,
    jobs: [],
  })
}

test('a failed status request names what is down', () => {
  assert.equal(healthFromError(new ApiError(0, 'unreachable', 'x')).kind, 'api_offline')
  assert.equal(healthFromError(new ApiError(500, 'http_error', 'x')).kind, 'api_offline') // the dev proxy, API down
  assert.equal(healthFromError(new ApiError(503, 'database_unavailable', 'x')).kind, 'db_down')
  assert.equal(healthFromError(new ApiError(503, 'database_not_ready', 'x')).kind, 'db_migrating')
  assert.equal(healthFromError(new ApiError(500, 'internal_error', 'boom')).kind, 'unknown_error')
  assert.equal(healthFromError(new TypeError('x')).kind, 'unknown_error')
})

test('only an unreachable API or database blocks the screens', () => {
  assert.equal(blockingMessage(healthFromError(new ApiError(503, 'database_unavailable', 'x'))), 'The database is unavailable.')
  assert.equal(blockingMessage(status('delayed', 900)), null)
  assert.equal(blockingMessage({ kind: 'demo' }), null)
})

test('the header says Live only for fresh data on an open socket', () => {
  assert.deepEqual(
    [healthLabel(status('live', 40), 'live', NOW).text, healthLabel(status('live', 40), 'live', NOW).tone],
    ['Live', 'green'],
  )
  assert.equal(healthLabel(status('live', 40), 'offline', NOW).text, 'Updates paused')
  assert.equal(healthLabel(status('delayed', 754), 'live', NOW).text, 'Delayed 12m')
  assert.equal(healthLabel(status('no_data', null), 'live', NOW).text, 'No intraday data')
  assert.equal(healthLabel({ kind: 'db_down', message: 'x' }, 'live', NOW).tone, 'red')
  assert.equal(healthLabel({ kind: 'demo' }, 'live', NOW).text, 'Demo data')
})

test('a closed market shows when the newest capture was taken', () => {
  const closed = status('closed', 60 * 60 * 17)
  assert.equal(healthLabel(closed, 'live', NOW).text, 'Data Yesterday 17:30')
  assert.equal(healthLabel(status('closed', null), 'live', NOW).text, 'No captures yet')
})

test('ages read in the largest sensible unit', () => {
  assert.deepEqual([fmtAge(42), fmtAge(754), fmtAge(3 * 3600 + 120), fmtAge(3 * 86400)], ['42s', '12m', '3h 2m', '3d'])
})

test('the capture job shown is the one tried last, across providers', () => {
  const job = (provider: string, at: string, dataset = 'fno_capture') => ({
    provider, dataset, last_attempt_at: at, last_status: 'succeeded', last_error_code: null, last_success_at: at,
  })
  const picked = captureJob([
    job('dhan', '2026-12-04T04:58:00+00:00'),
    job('upstox', '2026-12-04T04:59:00+00:00'),
    job('yfinance', '2026-12-04T05:00:00+00:00', 'watchlist_daily'),
  ])
  assert.equal(picked?.provider, 'upstox')
  assert.equal(captureJob([]), null)
})

test('only known live event kinds count, and a burst bumps each kind once', () => {
  assert.equal(eventKind('{"kind":"candle","data":{}}'), 'candle')
  assert.equal(eventKind('{"kind":"chain"}'), null)
  assert.equal(eventKind('null'), null)
  assert.equal(eventKind('not json'), null)
  assert.equal(eventKind(new ArrayBuffer(2)), null)
  assert.deepEqual(bumpVersions({ candle: 1, pattern: 0, alert: 4 }, ['candle', 'candle', 'alert']), { candle: 2, pattern: 0, alert: 5 })
})
