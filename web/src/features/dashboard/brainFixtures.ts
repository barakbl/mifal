import type { BrainNumber, BrainStatKey, BrainStats } from '@/lib/api/types'
import { BRAIN_LABEL } from './brainLib'

const num = (key: BrainStatKey, count: number | null, over: Partial<BrainNumber> = {}): BrainNumber => ({
  key, count, recorded_since: null, reasons: [], ...over,
})

/** Every key, 0 unless named; `null` = not recorded. */
export function brainStats(counts: Partial<Record<BrainStatKey, number | null>> = {}, over: Partial<BrainStats> = {}): BrainStats {
  const keys = Object.keys(BRAIN_LABEL) as BrainStatKey[]
  return {
    from: '2026-12-16T00:00:00+00:00', to: '2026-12-23T00:00:00+00:00', empty: false,
    totals: { start: 40, entered: 3, left: 1, end: 42 },
    numbers: keys.map((k) => num(k, k in counts ? (counts[k] as number | null) : 0)),
    weeks: [
      { week: '2026-12-14', entered: 2, left: 0, notes: 41 },
      { week: '2026-12-21', entered: 1, left: 1, notes: 42 },
    ],
    too_few_failures: false, judge_shown: true, items: null, ...over,
  }
}

export { num as brainNumber }
