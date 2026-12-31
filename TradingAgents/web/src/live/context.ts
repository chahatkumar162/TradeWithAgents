import { createContext, useContext } from 'react'
import type { DataHealth, FeedStatus, Versions } from './status.ts'

export type { FeedStatus } from './status.ts'

export interface LiveState {
  status: FeedStatus
  lastEventAt: number | null
  /** Rises after any stored change, and after a reconnect when missed events are re-read over REST. */
  version: number
  /** The same per event kind, so a screen refetches only for the changes it shows. */
  versions: Versions
  /** Rises only after a reconnect: for screens that poll instead of following events. */
  resync: number
  health: DataHealth
  /** Read the data status again now. */
  recheck: () => void
}

export const LiveContext = createContext<LiveState>({
  status: 'connecting',
  lastEventAt: null,
  version: 0,
  versions: { candle: 0, pattern: 0, alert: 0 },
  resync: 0,
  health: { kind: 'checking' },
  recheck: () => undefined,
})

export const useLive = (): LiveState => useContext(LiveContext)
