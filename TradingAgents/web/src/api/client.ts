const BASE = '/api/v1'

type Params = Record<string, string | number | boolean | undefined>

export class ApiError extends Error {
  readonly status: number
  readonly code: string

  constructor(status: number, code: string, message: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

function url(path: string, params?: Params): string {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(params ?? {})) {
    if (value !== undefined) query.set(key, String(value))
  }
  const text = query.toString()
  return `${BASE}${path}${text ? `?${text}` : ''}`
}

type ErrorBody = { error?: { code?: string; message?: string } } | null

/** One HTTP call: an unreachable API and any non-2xx answer both become an ApiError. */
async function send(target: string, init: RequestInit): Promise<Response> {
  let res: Response
  try {
    res = await fetch(target, init)
  } catch (error) {
    if (init.signal?.aborted) throw error
    throw new ApiError(0, 'unreachable', 'The API cannot be reached. Is it running?')
  }
  if (res.ok) return res
  let code = 'http_error'
  let message = `The request failed (${res.status}).`
  try {
    const body = (await res.json()) as ErrorBody
    code = body?.error?.code ?? code
    message = body?.error?.message ?? message
  } catch {
    // The body is not the API's error shape; keep the status message.
  }
  throw new ApiError(res.status, code, message)
}

const request = (path: string, params?: Params, signal?: AbortSignal): Promise<Response> =>
  send(url(path, params), { signal })

const pendingReads = new Map<string, Promise<unknown>>()

export function get<T>(path: string, params?: Params, signal?: AbortSignal): Promise<T> {
  const load = () => request(path, params, signal).then((response) => response.json() as Promise<T>)
  if (signal) return load()
  const key = url(path, params)
  const existing = pendingReads.get(key)
  if (existing) return existing as Promise<T>
  const pending = load().finally(() => {
    if (pendingReads.get(key) === pending) pendingReads.delete(key)
  })
  pendingReads.set(key, pending)
  return pending
}

export async function del<T>(path: string, params?: Params, signal?: AbortSignal): Promise<T> {
  const res = await send(url(path, params), { method: 'DELETE', signal })
  pendingReads.clear()
  return res.json() as Promise<T>
}

export async function getText(path: string, params?: Params, signal?: AbortSignal): Promise<string> {
  return (await request(path, params, signal)).text()
}

export async function post<T>(path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const res = await send(`${BASE}${path}`, {
    method: 'POST',
    signal,
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  pendingReads.clear()
  return res.json() as Promise<T>
}

export const sym = (symbol: string): string => encodeURIComponent(symbol)
