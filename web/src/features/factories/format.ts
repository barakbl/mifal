const rtf = new Intl.RelativeTimeFormat('en', { numeric: 'auto' })

/** Parse an ISO timestamp; treats timezone-less values as UTC. */
export function parseTime(iso: string): number {
  const hasTz = /[zZ]|[+-]\d{2}:?\d{2}$/.test(iso)
  return new Date(hasTz ? iso : `${iso}Z`).getTime()
}

export function relativeTime(iso: string, now = Date.now()): string {
  const t = parseTime(iso)
  if (Number.isNaN(t)) return ''
  const sec = Math.round((t - now) / 1000)
  const abs = Math.abs(sec)
  if (abs < 45) return 'just now'
  const units: [Intl.RelativeTimeFormatUnit, number][] = [
    ['year', 31536000], ['month', 2592000], ['week', 604800], ['day', 86400], ['hour', 3600], ['minute', 60],
  ]
  for (const [unit, s] of units) {
    if (abs >= s) return rtf.format(Math.round(sec / s), unit)
  }
  return 'just now'
}
