import type { BoardCard } from '@/lib/api/types'
import { useRun } from '@/features/runs/hooks'
import { ModelEffortSheet } from './ModelEffortSheet'

/** The board's "Model & effort…" sheet of a card: the Planner's tip comes from the card's latest run. */
export function BoardModelSheet({ number, card, onClose }: { number: number | null; card: BoardCard | undefined; onClose: () => void }) {
  const run = card?.run ?? null
  const q = useRun(run?.ticket ?? '', run?.seq ?? 0, number != null && run != null)
  return (
    <ModelEffortSheet
      number={number ?? 0}
      open={number != null}
      onOpenChange={(o) => { if (!o) onClose() }}
      tip={q.data?.record.coder_tip ?? null}
    />
  )
}
