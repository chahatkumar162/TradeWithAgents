import assert from 'node:assert/strict'
import { afterEach, test } from 'node:test'
import { ApiError, del, get, post } from '../src/api/client.ts'

const realFetch = globalThis.fetch
afterEach(() => {
  globalThis.fetch = realFetch
})

function deferredFetch() {
  let calls = 0
  let release: () => void = () => undefined
  const gate = new Promise<void>((resolve) => { release = resolve })
  globalThis.fetch = (async (_url: string | URL | Request, init?: RequestInit) => {
    calls += 1
    if (!init?.method) await gate
    return Response.json({ ok: true })
  }) as typeof fetch
  return { calls: () => calls, release }
}

test('simultaneous reads of one URL share a request', async () => {
  const server = deferredFetch()
  const first = get('/same', { a: 1 })
  assert.equal(get('/same', { a: 1 }), first)
  assert.notEqual(get('/same', { a: 2 }), first)
  assert.equal(server.calls(), 2)
  server.release()
  await first
})

test('an abortable read never joins a shared request', async () => {
  const server = deferredFetch()
  const shared = get('/abortable')
  assert.notEqual(get('/abortable', undefined, new AbortController().signal), shared)
  server.release()
  await shared
})

test('a successful write starts later reads afresh', async () => {
  const server = deferredFetch()
  const before = get('/watchlist')
  await post('/watchlist', { symbol: 'NIFTY' })
  const afterPost = get('/watchlist')
  assert.notEqual(afterPost, before)
  await del('/watchlist/NIFTY')
  assert.notEqual(get('/watchlist'), afterPost)
  server.release()
  await Promise.all([before, afterPost])
})

test('a settled read is not cached, and a failure is retried on the next call', async () => {
  globalThis.fetch = (async () => { throw new TypeError('offline') }) as typeof fetch
  await assert.rejects(get('/flaky'), (error: unknown) => error instanceof ApiError && error.status === 0)
  globalThis.fetch = (async () => Response.json({ value: 1 })) as typeof fetch
  assert.deepEqual(await get('/flaky'), { value: 1 })
})

test('an API error keeps its code and message', async () => {
  globalThis.fetch = (async () => Response.json(
    { error: { code: 'database_unavailable', message: 'The database is unavailable.' } }, { status: 503 },
  )) as typeof fetch
  await assert.rejects(get('/down'), (error: unknown) => error instanceof ApiError && error.code === 'database_unavailable')
})

test('every method reports an unreachable API the same way', async () => {
  globalThis.fetch = (async () => { throw new TypeError('fetch failed') }) as typeof fetch
  const unreachable = (error: unknown) => error instanceof ApiError && error.status === 0 && error.code === 'unreachable'
  await assert.rejects(get('/x'), unreachable)
  await assert.rejects(post('/x'), unreachable)
  await assert.rejects(del('/x'), unreachable)
})
