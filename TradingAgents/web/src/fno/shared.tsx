import type { ReactNode } from 'react'
import type { DataMetaOut, Freshness } from '../api/types.ts'
import { Chip } from '../components/ui.tsx'
import { FRESHNESS, freshnessTitle } from './labels.ts'

export function FreshnessChip({ meta }: { meta: DataMetaOut }) {
  const state = FRESHNESS[meta.freshness]
  return (
    <span title={freshnessTitle(meta)}>
      <Chip tone={state.tone}>{state.label}</Chip>
    </span>
  )
}

export function FreshnessText({ value }: { value: Freshness }) {
  const state = FRESHNESS[value]
  return <Chip tone={state.tone}>{state.label}</Chip>
}

export function Unavailable({ reason }: { reason?: string }) {
  return (
    <p className="fno-unavailable">
      <strong>Data unavailable.</strong> {reason && <span>{reason}</span>}
    </p>
  )
}

export function BiasTag({ bias, children }: { bias: 'bullish' | 'bearish' | 'neutral'; children: ReactNode }) {
  return <span className={`fno-tag fno-tag-${bias}`}>{children}</span>
}
