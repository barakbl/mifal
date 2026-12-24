import type { StepTimeView } from '@/lib/api/types'

/** "2 h", "1 h 30 min", "45 min" for a number of seconds. */
export function durationText(seconds: number): string {
  const min = Math.round(seconds / 60)
  if (min >= 60) return min % 60 === 0 ? `${min / 60} h` : `${Math.floor(min / 60)} h ${min % 60} min`
  return `${Math.max(min, 1)} min`
}

/** #1405: the limit of a long step and its extensions: "2 h + 1 h, extension 1 of 2" ("2 h" while it has none). */
export function stepTimeLabel(t: Pick<StepTimeView, 'base_s' | 'extra_s' | 'extensions' | 'max_extensions'>): string {
  const limit = t.extra_s > 0 ? `${durationText(t.base_s)} + ${durationText(t.extra_s)}` : durationText(t.base_s)
  return t.extensions > 0 ? `${limit}, extension ${t.extensions} of ${t.max_extensions}` : limit
}

/** The answers the question offers: minutes to add, or stop. */
export const TIME_CHOICES = [
  { id: '60', label: '1 more hour', minutes: 60 },
  { id: '120', label: '2 more hours', minutes: 120 },
] as const
