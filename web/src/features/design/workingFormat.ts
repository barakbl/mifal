// Small formatters of the studio's `Working` box (#663).

/** No trace line for this long: a calm note that the agent may be thinking (it is not an error). Claude 5.6 shows a
 *  thinking summary only after the thinking ends, so a long silence is normal: five minutes, not two (#1349). */
export const STALE_MS = 300_000

/** "4 s ago", "3 min ago" */
export function ago(ms: number): string {
  const s = Math.max(0, Math.round(ms / 1000))
  return s < 60 ? `${s} s ago` : `${Math.round(s / 60)} min ago`
}

/** `[300, 480]` → "usually 5–8 min"; under a minute and a half → "usually about a minute" */
export function usually(range: [number, number] | null | undefined): string | null {
  if (!range) return null
  if (range[1] < 90) return 'usually about a minute'
  const lo = Math.max(1, Math.round(range[0] / 60))
  const hi = Math.max(1, Math.round(range[1] / 60))
  return lo === hi ? `usually about ${lo} min` : `usually ${lo}–${hi} min`
}

