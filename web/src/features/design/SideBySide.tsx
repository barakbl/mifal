// The options next to each other (desktop): one frame per built option of the active round, each with its direction and
// "Pick this option". On a phone only the tabs are shown.
import { Hint } from '@/components/hint'
import { CheckCircle2Icon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import type { PlannedOption } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { DemoFrame } from './DemoFrame'
import { optionLabel } from './options'
import { latestVersion } from './versions'

const COLS: Record<number, string> = { 1: 'grid-cols-1', 2: 'grid-cols-2', 3: 'grid-cols-2 xl:grid-cols-3' }

export function SideBySide({ number, options, versionsOf, picked, picking, onPick }: {
  number: number
  /** the built options of the active round */
  options: PlannedOption[]
  versionsOf: (id: string) => string[]
  picked: string | null; picking: boolean; onPick: (id: string) => void
}) {
  return (
    <div data-testid="side-by-side" className={cn('grid gap-3', COLS[Math.min(3, Math.max(1, options.length))])}>
      {options.map((o) => {
        const version = latestVersion(versionsOf(o.id))
        return (
          <section key={o.id} aria-label={optionLabel(o)} data-testid={`side-${o.id}`} className={cn('min-w-0 space-y-2 rounded-xl border p-2.5', picked === o.id && 'border-brand ring-1 ring-brand/40')}>
            <div className="space-y-0.5">
              <h3 className="flex items-center gap-1.5 text-sm font-medium">
                {optionLabel(o)} {picked === o.id && <CheckCircle2Icon className="size-4 text-brand" aria-label="Picked" />}
              </h3>
              {o.direction && <p className="line-clamp-2 text-xs text-muted-foreground"><Hint text={o.direction}>{o.direction}</Hint></p>}
            </div>
            {version && <DemoFrame number={number} option={o.id} version={version} className="h-[55dvh]" />}
            {picked === o.id ? (
              <p className="text-xs font-medium text-brand">Picked: changes go to this option</p>
            ) : (
              <Button size="sm" variant="outline" className="w-full max-md:h-11" data-testid={`side-pick-${o.id}`} disabled={picking} onClick={() => onPick(o.id)}>
                Pick this option
              </Button>
            )}
          </section>
        )
      })}
    </div>
  )
}
