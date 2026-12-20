import type { BrainImpactFlag, BrainImpactNote } from '@/lib/api/types'

export type ImpactSortKey = 'title' | 'delivered' | 'relevant' | 'with_note' | 'missed' | 'fixed_after' | 'last_delivered'
export type ImpactSortDir = 'asc' | 'desc'

export const IMPACT_SORT_LABEL: Record<ImpactSortKey, string> = {
  title: 'Title', delivered: 'Delivered', relevant: 'Relevant', with_note: 'With it', missed: 'Missed',
  fixed_after: 'Fixed after', last_delivered: 'Last delivered',
}

export const FLAG_LABEL: Record<BrainImpactFlag, string> = {
  only_filler: 'only ever filler',
  failure_with_it: 'failure still happens with it',
  missed: 'missed delivery',
  code_changed: 'cites code that changed',
}

export const FLAG_HINT: Record<BrainImpactFlag, string> = {
  only_filler: 'The note went into prompts only to fill up to the minimum, never because it matched a failure or the step’s files.',
  failure_with_it: 'A failure the note warns about happened although the note was in the Coder’s prompt.',
  missed: 'A failure the note warns about happened and the note was not in the Coder’s prompt.',
  code_changed: 'The note cites code that is gone or changed. A re-check will look at it.',
}

/** The fix rate of a note: n of m fix rounds that had it passed; -1 when it had none (sorts last). */
const fixRate = (r: BrainImpactNote) => (r.fixed_after.m ? r.fixed_after.n / r.fixed_after.m : -1)
const when = (r: BrainImpactNote) => (r.last_delivered ? Date.parse(r.last_delivered) || 0 : 0)

/** A sorted copy; ties keep the title order. */
export function sortImpact(rows: BrainImpactNote[], key: ImpactSortKey, dir: ImpactSortDir): BrainImpactNote[] {
  const sign = dir === 'asc' ? 1 : -1
  const value = (r: BrainImpactNote): number => (key === 'fixed_after' ? fixRate(r) : key === 'last_delivered' ? when(r) : key === 'title' ? 0 : r[key])
  return [...rows].sort((a, b) => {
    const byTitle = a.title.localeCompare(b.title)
    if (key === 'title') return sign * byTitle
    return sign * (value(a) - value(b)) || byTitle
  })
}

export const percent = (share: number) => `${Math.round(share * 100)}%`

export const formatBytes = (n: number) => (n >= 1024 ? `${(n / 1024).toFixed(1)} KB` : `${n} B`)

/** "107 of 141 (76%)", or "none yet". */
export function rateText(n: number, m: number): string {
  return m ? `${n} of ${m} (${percent(n / m)})` : 'none yet'
}
