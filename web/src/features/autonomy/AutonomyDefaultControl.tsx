import { SlidersHorizontalIcon } from 'lucide-react'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import type { Autonomy } from '@/lib/api/types'
import { useBoardAutonomy, useSetBoardAutonomy } from './hooks'
import { AUTONOMY_LEVELS, DEFAULT_AUTONOMY } from './lib'

const ITEMS = AUTONOMY_LEVELS.map((l) => ({ value: String(l.level), label: `${l.short} · ${l.label}` }))

/** The board's default autonomy level, next to the deploy-verify setting: the level of every ticket without its own. */
export function AutonomyDefaultControl({ workflow }: { workflow: string }) {
  const q = useBoardAutonomy(workflow)
  const save = useSetBoardAutonomy(workflow)
  const current = save.isPending ? (save.variables ?? DEFAULT_AUTONOMY) : (q.data?.level ?? DEFAULT_AUTONOMY)
  return (
    <div className="flex items-center gap-1.5" data-testid="autonomy-default-control">
      <SlidersHorizontalIcon className="size-3.5 text-muted-foreground" aria-hidden />
      <Select value={String(current)} items={ITEMS} onValueChange={(v) => save.mutate(Number(v) as Autonomy)} disabled={!q.data}>
        <SelectTrigger aria-label="Default autonomy" data-testid="autonomy-default" className="h-8 w-auto min-w-40 max-md:h-11">
          <SelectValue />
        </SelectTrigger>
        <SelectContent alignItemWithTrigger={false}>
          {AUTONOMY_LEVELS.map((l) => (
            <SelectItem key={l.level} value={String(l.level)} className="min-h-11 md:min-h-0">{l.short} · {l.label}</SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  )
}
