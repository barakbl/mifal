import { ArchiveIcon, ArchiveRestoreIcon, ArrowRightIcon, Trash2Icon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import type { Idea } from '@/lib/api/types'
import { ACTION_BTN } from './touch'

interface Props {
  idea: Idea
  onTriage: () => void
  onClose: () => void
  onReopen: () => void
  onDelete: () => void
  busy?: boolean
}

/** Move to Triage, Close or Reopen, Delete: always with their words, in one left-aligned group, 44 px high (never two
 *  lone icons at opposite edges, also when the idea is In work). */
export function ActionRow({ idea, onTriage, onClose, onReopen, onDelete, busy }: Props) {
  const m = idea.maturity
  return (
    <div role="group" aria-label="Idea actions" data-testid="idea-action-row" className="flex flex-wrap items-center gap-2">
      {(m === 'ready' || m === 'shaping') && (
        <Button type="button" className={ACTION_BTN} onClick={onTriage}>
          <ArrowRightIcon aria-hidden />Move to Triage
        </Button>
      )}
      {m === 'closed' ? (
        <Button type="button" variant="outline" className={ACTION_BTN} disabled={busy} onClick={onReopen}>
          <ArchiveRestoreIcon aria-hidden />Reopen idea
        </Button>
      ) : (
        <Button type="button" variant="outline" className={ACTION_BTN} disabled={busy} onClick={onClose}>
          <ArchiveIcon aria-hidden />Close idea
        </Button>
      )}
      <Button type="button" variant="outline" className={`${ACTION_BTN} text-destructive hover:bg-destructive/10 hover:text-destructive`} onClick={onDelete}>
        <Trash2Icon aria-hidden />Delete
      </Button>
    </div>
  )
}
