import type { DataMetaOut, Freshness } from '../api/types.ts'
import { fmtWhen } from '../lib/format.ts'

export const FRESHNESS: Record<Freshness, { label: string; tone: 'green' | 'amber' | 'red' | 'grey' }> = {
  live: { label: 'Live', tone: 'green' },
  delayed: { label: 'Delayed', tone: 'amber' },
  eod: { label: 'End of day', tone: 'grey' },
  stale: { label: 'Stale', tone: 'red' },
  unavailable: { label: 'Unavailable', tone: 'grey' },
}

export const STATE_TEXT: Record<string, string> = {
  call_buying: 'Call buying',
  call_writing: 'Call writing',
  call_short_covering: 'Call short covering',
  call_long_unwinding: 'Call long unwinding',
  put_buying: 'Put buying',
  put_writing: 'Put writing',
  put_short_covering: 'Put short covering',
  put_long_unwinding: 'Put long unwinding',
  oi_added_price_flat: 'OI added, premium flat',
  oi_reduced_price_flat: 'OI reduced, premium flat',
  unclear: 'No clear activity',
  no_data: 'Data unavailable',
}

export const FUTURES_LABEL: Record<string, string> = {
  long_buildup: 'Long build-up',
  short_buildup: 'Short build-up',
  short_covering: 'Short covering',
  long_unwinding: 'Long unwinding',
  unclear: 'No clear signal',
  roll_distorted: 'Roll distorted',
  no_oi: 'No OI data',
}

export const STRENGTH_DOTS: Record<string, string> = { strong: '\u25CF\u25CF\u25CF', moderate: '\u25CF\u25CF', weak: '\u25CF', none: '' }

export function freshnessTitle(meta: DataMetaOut): string {
  const when = meta.as_of ? `${meta.as_of_kind === 'received' ? 'Received' : 'As of'} ${fmtWhen(meta.as_of)} IST` : meta.period ? `Period ${meta.period}` : ''
  return [meta.source ? `Source: ${meta.source}` : '', when, meta.note].filter(Boolean).join(' \u00B7 ')
}
