import { ListChecksIcon } from 'lucide-react'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import type { NetLoopState, NetView } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { useAddNetCheck } from './hooks'

const WHY = {
  targets_met: 'Every target was reached.',
  plateau: 'More rounds stopped paying off.',
  budget: 'The budget ran out before the targets were reached.',
} as const

/** What the net ended with: why it stopped, what is still not covered, and the action that puts it into the dev workflow. */
export function FinalReport({ net, loop }: { net: NetView; loop: NetLoopState }) {
  const repo = useRepoId()
  const add = useAddNetCheck(net.issue)
  const why = WHY[loop.stop.state as keyof typeof WHY]
  return (
    <section className="rounded-2xl border bg-card p-4 sm:p-5" data-testid="net-report">
      <h2 className="text-sm font-semibold">Final report</h2>
      <p className="mt-1 text-sm">{why}</p>
      <h3 className="mt-4 text-xs font-medium text-muted-foreground">Still not covered · {loop.uncovered.length}</h3>
      {loop.uncovered.length === 0 ? (
        <p className="mt-1 text-sm text-muted-foreground" data-testid="net-uncovered-none">Nothing: every surface item is covered.</p>
      ) : (
        <ul className="mt-1 grid max-h-56 gap-1 overflow-y-auto text-sm" data-testid="net-uncovered">
          {loop.uncovered.map((u) => <li key={u} className="rounded-md bg-muted/40 px-2 py-1 break-all">{u}</li>)}
        </ul>
      )}
      <div className="mt-4 flex flex-wrap items-center gap-2">
        {loop.check_ticket == null ? (
          <Button className="max-md:h-11" data-testid="net-add-check" onClick={() => add.mutate()} disabled={add.isPending}>
            <ListChecksIcon /> {add.isPending ? 'Adding…' : 'Add the Safety net check to the dev workflow'}
          </Button>
        ) : (
          <span role="status" data-testid="net-check-ticket" className="inline-flex min-h-11 items-center gap-2 rounded-lg bg-status-ok/10 px-3 text-sm text-status-ok-text md:min-h-9">
            <ListChecksIcon className="size-4" aria-hidden /> <Link to={repoPath(repo, `/?issue=${loop.check_ticket}`)} className="underline-offset-2 hover:underline" data-testid="net-check-link">Ticket #{loop.check_ticket}</Link> adds the check
          </span>
        )}
      </div>
    </section>
  )
}
