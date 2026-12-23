import { LoaderCircleIcon, Undo2Icon } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { chId, dayLabel } from '@/features/challenger/lib'
import { useRetiredByChallenger, useUndoChallengerAction } from '@/features/challenger/hooks'
import type { ChallengeAction } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { ChallengerMark } from '@/features/challenger/ChallengerMark'

function Row({ a, busy, error, onUndo }: { a: ChallengeAction; busy: boolean; error: string | null; onUndo: () => void }) {
  return (
    <li data-testid={`retired-by-challenger-${a.id}`} className="flex flex-col gap-2 rounded-xl border bg-card p-3 shadow-[var(--shadow-card)] sm:p-4">
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
        <ChallengerMark aria-hidden className="size-4 shrink-0 text-brand" />
        <span>Retired by the Challenger · {dayLabel(a.at)}{a.challenge_id != null ? ` · ${chId(a.challenge_id)}` : ''}</span>
      </p>
      <h4 className="text-sm font-medium break-words">{a.title || a.note}</h4>
      {a.why && <p className="text-sm break-words text-muted-foreground" data-testid="retired-by-challenger-why">{a.why}</p>}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <Button type="button" size="sm" variant="outline" className="max-md:min-h-11 max-sm:w-full" data-testid="retired-by-challenger-undo" disabled={busy || !a.undoable} aria-busy={busy || undefined} aria-label={`Undo: put “${a.title || a.note}” back`} onClick={onUndo}>
          {busy ? <LoaderCircleIcon aria-hidden className="animate-spin" /> : <Undo2Icon aria-hidden />}Undo
        </Button>
        {a.undo_until && <span className="text-xs text-muted-foreground">until {dayLabel(a.undo_until)}</span>}
      </div>
      {error && <p role="alert" data-testid="retired-by-challenger-error" className="text-sm text-status-fail-text">{error}</p>}
    </li>
  )
}

/** "Retired by the Challenger": the notes it took out of the brain itself, each with Undo. Not rendered when there are none, or while the Challenger is off. */
export function RetiredByChallenger() {
  const repo = useRepoId()
  const list = useRetiredByChallenger(repo)
  const undo = useUndoChallengerAction(repo)
  const rows = list.data ?? []
  if (rows.length === 0) return null
  return (
    <section aria-labelledby="retired-by-challenger-title" data-testid="retired-by-challenger">
      <h3 id="retired-by-challenger-title" className="mb-3 flex items-center gap-2 text-sm font-semibold"><ChallengerMark className="size-4 text-brand" aria-hidden />Retired by the Challenger <span className="font-normal text-muted-foreground">({rows.length})</span></h3>
      <ul className="flex flex-col gap-3" aria-label="Notes retired by the Challenger">
        {rows.map((a) => (
          <Row
            key={a.id} a={a} busy={undo.isPending && undo.variables === a.id}
            error={undo.isError && undo.variables === a.id ? (undo.error instanceof Error && undo.error.message ? undo.error.message : 'The server refused.') : null}
            onUndo={() => undo.mutate(a.id, { onSuccess: () => toast.success('Note put back', { description: `“${a.title || a.note}” goes into prompts again from the next run.` }) })}
          />
        ))}
      </ul>
    </section>
  )
}
