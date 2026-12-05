import type { AttentionItem } from '@/lib/api/types'
import { useNow } from '@/lib/format-run'
import { InboxRow } from './InboxRow'
import { useAttentionAction } from './useAttentionAction'

/** The rows of the inbox (already sorted and filtered); `limit` cuts the list (the home page shows five). */
export function InboxList({ items, limit, label = 'Needs you' }: { items: AttentionItem[]; limit?: number; label?: string }) {
  const now = useNow(items.length > 0, 30_000)
  const { states, run, markDone, discussing, setDiscuss } = useAttentionAction()
  const shown = limit ? items.slice(0, limit) : items
  return (
    <ul aria-label={label} data-testid="inbox-list" className="flex flex-col gap-2">
      {shown.map((item) => <InboxRow key={item.id} item={item} now={now} state={states[item.id]} onRun={run} onApplied={markDone} discussing={!!item.problem_key && !!discussing[item.problem_key]} onDiscuss={(open) => item.problem_key && setDiscuss(item.problem_key, open)} />)}
    </ul>
  )
}
