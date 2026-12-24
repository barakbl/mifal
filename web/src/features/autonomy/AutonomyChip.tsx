import { SlidersHorizontalIcon } from 'lucide-react'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { AutonomyPicker } from './AutonomyPicker'
import { useIssueAutonomy, useSetIssueAutonomy } from './hooks'
import { APPLIES_NEXT, autonomyLabel } from './lib'

/**
 * The ticket's current autonomy level as a chip (ticket page, run page). Tapping it opens the picker; a change is said to
 * apply from the next planning step (the Planner reads the level at the start of its step).
 */
export function AutonomyChip({ number, className }: { number: number; className?: string }) {
  const q = useIssueAutonomy(number)
  const set = useSetIssueAutonomy(number)
  if (!q.data) return null
  const { level, effective } = q.data
  return (
    <Popover>
      <PopoverTrigger
        data-testid="autonomy-chip"
        aria-label={`Autonomy: ${autonomyLabel(effective)}. Change`}
        className={cn(
          'inline-flex min-h-8 flex-wrap items-center gap-x-1.5 gap-y-0 rounded-full border bg-card px-2.5 py-1 text-xs font-medium outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring/50 max-md:min-h-11',
          className,
        )}
      >
        <SlidersHorizontalIcon className="size-3.5 text-muted-foreground" aria-hidden />
        <span>Autonomy: {autonomyLabel(effective)}</span>
        {level == null && <span className="font-normal text-muted-foreground" data-testid="autonomy-chip-default">board default</span>}
      </PopoverTrigger>
      <PopoverContent align="start" className="w-[min(24rem,calc(100vw-2rem))] gap-3" data-testid="autonomy-popover">
        <AutonomyPicker value={effective} onChange={(l) => set.mutate(l)} disabled={set.isPending} label="Autonomy of this ticket" testIdPrefix="issue-autonomy" />
        {level != null && (
          <Button variant="outline" size="sm" className="max-md:h-11" disabled={set.isPending} data-testid="autonomy-use-default" onClick={() => set.mutate(null)}>
            Use the board default
          </Button>
        )}
        <p className="text-xs text-muted-foreground" data-testid="autonomy-applies">{APPLIES_NEXT}</p>
      </PopoverContent>
    </Popover>
  )
}
