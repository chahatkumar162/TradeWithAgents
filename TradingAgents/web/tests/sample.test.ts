import assert from 'node:assert/strict'
import { test } from 'node:test'
import { sampleChart, samplePulse, sampleTimes } from '../src/data/sample.ts'
import { fmtOi, fmtPct, marketOpen, tone } from '../src/lib/format.ts'

const IST_MS = 19_800_000
const istParts = (ms: number) => {
  const local = new Date(ms + IST_MS)
  return { weekday: local.getUTCDay(), minutes: local.getUTCHours() * 60 + local.getUTCMinutes() }
}

test('intraday sample candles fall inside weekday NSE sessions, in order', () => {
  for (const timeframe of ['1m', '5m', '15m', '60m']) {
    const times = sampleTimes(timeframe)
    assert.equal(times.length, 90)
    for (const [index, at] of times.entries()) {
      const { weekday, minutes } = istParts(at)
      assert.ok(weekday >= 1 && weekday <= 5, `${timeframe} bar on a weekend`)
      assert.ok(minutes >= 9 * 60 + 15 && minutes < 15 * 60 + 30, `${timeframe} bar at minute ${minutes}`)
      if (index > 0) assert.ok(at > times[index - 1])
    }
  }
  assert.equal(istParts(sampleTimes('15m').at(-1)!).minutes, 14 * 60 + 30)
})

test('daily sample candles skip weekends and only the last bar is live', () => {
  assert.ok(sampleTimes('1d').every((at) => ![0, 6].includes(new Date(at).getUTCDay())))
  const bars = sampleChart('15m').bars
  assert.deepEqual(bars.map((bar) => bar.complete).filter((complete) => !complete).length, 1)
  assert.equal(bars.at(-1)?.complete, false)
})

test('the demo pulse has unique markets and counts only weighted ones', () => {
  const keys = samplePulse.items.map((item) => item.key)
  assert.equal(new Set(keys).size, keys.length)
  assert.ok(samplePulse.used.every((key) => keys.includes(key)))
  assert.ok(!samplePulse.used.includes('gold') && !samplePulse.used.includes('bitcoin'))
  const vix = samplePulse.items.find((item) => item.key === 'india_vix')
  assert.equal(vix?.impact_score, 3) // a falling VIX is risk-on for Indian equities
})

test('Indian units, signs and tones', () => {
  assert.deepEqual([fmtOi(250_000), fmtOi(32_000_000), fmtOi(999)], ['2.5L', '3.2Cr', '999'])
  assert.deepEqual([fmtPct(0.4), fmtPct(-0.4), fmtPct(null)], ['+0.40%', '-0.40%', '\u2014'])
  assert.deepEqual([tone(1), tone(-1), tone(0), tone(null)], ['up', 'down', 'flat', 'flat'])
})

test('the market clock opens at 09:15 and closes at 15:30 IST on weekdays', () => {
  assert.equal(marketOpen(new Date('2026-12-04T03:44:00Z')), false) // 09:14 IST
  assert.equal(marketOpen(new Date('2026-12-04T03:45:00Z')), true) // 09:15 IST
  assert.equal(marketOpen(new Date('2026-12-04T09:59:00Z')), true) // 15:29 IST
  assert.equal(marketOpen(new Date('2026-12-04T10:00:00Z')), false) // 15:30 IST
  assert.equal(marketOpen(new Date('2026-12-05T05:00:00Z')), false) // Saturday
})
