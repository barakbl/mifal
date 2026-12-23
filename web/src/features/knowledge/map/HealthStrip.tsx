import { XIcon } from 'lucide-react'
import type { BrainMapNote, HealthKey } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { HEALTH, ISSUE_KEYS, healthCounts, realNotes } from './health'
import { HealthMark, OkMark } from './HealthMark'

/** The health summary over the map: what needs attention in the repo, as counts. A click on a count filters the boxes
 *  (any of the chosen); a chosen count shows an x and a click removes it. All healthy: no counts. */
export function HealthStrip({ repo, notes, filters, onToggle, onClear, floating }: {
  repo: string
  /** on the desktop map: a card that floats over the canvas, not a row */
  floating?: boolean
  notes: BrainMapNote[]
  filters: ReadonlySet<HealthKey>
  onToggle: (k: HealthKey) => void
  onClear: () => void
}) {
  const counts = healthCounts(notes)
  const total = realNotes(notes).length
  const issues = ISSUE_KEYS.reduce((s, k) => s + counts[k], 0)
  const chip = (k: HealthKey) => {
    const info = HEALTH.find((h) => h.key === k)!
    const on = filters.has(k)
    if (!counts[k] && !on) return null
    return (
      <button
        key={k}
        type="button"
        data-testid={`health-${k}`}
        aria-pressed={on}
        aria-label={on ? `Remove the filter: ${info.long}` : `${counts[k]} ${info.hint}`}
        onClick={() => onToggle(k)}
        className={cn(
          'inline-flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border px-3 text-xs outline-none transition-colors max-md:h-9 focus-visible:ring-2 focus-visible:ring-ring',
          on ? 'border-primary bg-primary/10 text-foreground' : 'bg-card text-muted-foreground hover:bg-muted hover:text-foreground',
        )}
      >
        <HealthMark k={k} />
        <strong className="tabular-nums text-foreground">{counts[k]}</strong> {info.label}
        {on && <XIcon aria-hidden className="size-3.5" />}
      </button>
    )
  }
  return (
    <div
      role="group"
      aria-label="Note health"
      data-testid="health-strip"
      className={cn(
        'flex flex-nowrap items-center gap-2 overflow-x-auto text-xs [scrollbar-width:thin]',
        floating ? 'pointer-events-auto max-w-[min(100%,42rem)] rounded-xl border bg-card/95 px-2.5 py-1.5 shadow-sm backdrop-blur' : 'shrink-0 border-b bg-background px-3 py-2',
      )}
    >
      <span className="shrink-0 font-medium text-muted-foreground">{repo}</span>
      {issues === 0 && filters.size === 0 ? (
        <span data-testid="health-ok" className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full bg-[var(--map-ok-bg)] px-3 py-1.5 font-medium text-[var(--map-ok)]">
          <OkMark />All {total} notes healthy
        </span>
      ) : ISSUE_KEYS.map(chip)}
      {(counts.new > 0 || filters.has('new')) && (
        <>
          <span aria-hidden className="h-4 w-px shrink-0 bg-border" />
          {chip('new')}
        </>
      )}
      {filters.size > 1 && <span className="shrink-0 whitespace-nowrap text-muted-foreground">any of these</span>}
      {filters.size > 0 && (
        <button type="button" data-testid="health-clear" onClick={onClear} className="shrink-0 whitespace-nowrap rounded-md px-2 py-1 text-xs text-muted-foreground underline-offset-2 hover:text-foreground hover:underline max-md:py-2">
          Clear filter{filters.size > 1 ? 's' : ''}
        </button>
      )}
    </div>
  )
}
