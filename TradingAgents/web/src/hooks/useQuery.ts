import { useCallback, useEffect, useState } from 'react'

export interface Query<T> {
  data: T | null
  error: Error | null
  reload: () => void
}

/** Runs `load` when `deps` change and keeps the previous data on screen while the next arrives. */
export function useQuery<T>(load: () => Promise<T>, deps: readonly unknown[]): Query<T> {
  const [state, setState] = useState<{ data: T | null; error: Error | null }>({ data: null, error: null })
  const [tick, setTick] = useState(0)

  useEffect(() => {
    let current = true
    load().then(
      (data) => current && setState({ data, error: null }),
      (error: Error) => current && setState((previous) => ({ data: previous.data, error })),
    )
    return () => {
      current = false
    }
    // `load` is a fresh closure each render; the caller's `deps` say when to run again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick])

  const reload = useCallback(() => setTick((n) => n + 1), [])
  return { ...state, reload }
}
