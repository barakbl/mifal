import { ArchiveIcon, ArchiveRestoreIcon, GitPullRequestArrowIcon, Trash2Icon } from 'lucide-react'
import { Hint } from '@/components/hint'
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

/** Move to Triage (filled only when the idea is Ready), Close or Reopen and Delete as icons with their names (tooltip and
 *  screen reader), all 44 px high. */
export function ActionRow({ idea, onTriage, onClose, onReopen, onDelete, busy }: Props) {
  const m = idea.maturity
  const canTriage = m === 'ready' || m === 'shaping'
  return (
    <div className="flex flex-col gap-1.5 lg:items-end">
      <div role="group" aria-label="Idea actions" data-testid="idea-action-row" className="flex flex-wrap items-center gap-2">
        {canTriage && (
          <Button type="button" variant={m === 'ready' ? 'default' : 'outline'} className={`${ACTION_BTN} max-md:flex-1`} onClick={onTriage}>
            <GitPullRequestArrowIcon aria-hidden />Move to Triage
          </Button>
        )}
        {m === 'closed' ? (
          <Hint text="Reopen this idea">
            <Button type="button" variant="outline" aria-label="Reopen idea" className="size-11" disabled={busy} onClick={onReopen}><ArchiveRestoreIcon aria-hidden /></Button>
          </Hint>
        ) : (
          <Hint text="Close this idea (kept, searchable, can be reopened)">
            <Button type="button" variant="outline" aria-label="Close idea" className="size-11" disabled={busy} onClick={onClose}><ArchiveIcon aria-hidden /></Button>
          </Hint>
        )}
        <Hint text="Delete permanently (short undo)">
          <Button type="button" variant="outline" aria-label="Delete" className="size-11 text-destructive hover:bg-destructive/10 hover:text-destructive" onClick={onDelete}><Trash2Icon aria-hidden /></Button>
        </Hint>
      </div>
      {canTriage && <p className="max-w-64 text-xs text-muted-foreground lg:text-right">Creates a GitHub issue from the brief. Best once the idea is Ready.</p>}
    </div>
  )
}
