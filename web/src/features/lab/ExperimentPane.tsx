import { ArrowLeftIcon } from 'lucide-react'
import { forwardRef } from 'react'
import { Link } from 'react-router'
import { Skeleton } from '@/components/ui/skeleton'
import type { LabListItem } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { chipOf, costLine, formatLabDate, statusLine } from './lib'
import { StateChip } from './StateChip'

/** "← All experiments" below md, where the pane replaces the list; the desktop keeps the list beside it. */
export function BackToList({ repo }: { repo: string }) {
  return (
    <Link id="back-to-list" data-action="back-to-list" to={repoPath(repo, '/lab')} className="-ml-1 inline-flex min-h-11 items-center gap-1.5 rounded-md px-1 text-sm font-medium text-muted-foreground outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 md:hidden">
      <ArrowLeftIcon className="size-4" aria-hidden /> All experiments
    </Link>
  )
}

export const PANE = 'mx-auto max-w-[50rem] px-4 py-4 sm:px-6 md:py-8'
export const PANE_TITLE = 'mt-2 text-xl font-semibold tracking-tight break-words outline-none md:mt-0'

/**
 * The reading pane of one experiment. The timeline of Question, Plan, Approval, Run and Verdict plugs in here (#1419 to #1422); until
 * then it shows what the list knows and the command that reads the rest. It makes no request of its own.
 */
export const ExperimentPane = forwardRef<HTMLHeadingElement, { repo: string; id: string; item: LabListItem | undefined; pending: boolean; failed: boolean }>(
  function ExperimentPane({ repo, id, item, pending, failed }, titleRef) {
    if (!item) {
      return (
        <div className={PANE} data-testid="lab-pane">
          <BackToList repo={repo} />
          {pending ? (
            <div aria-busy="true" aria-label="Loading the experiment" className="mt-2 grid gap-3 md:mt-0">
              <Skeleton className="h-6 w-2/3" /><Skeleton className="h-4 w-1/3" />
            </div>
          ) : (
            <>
              <h2 ref={titleRef} tabIndex={-1} className={PANE_TITLE}>{failed ? 'The experiment could not be loaded' : `There is no experiment ${id}`}</h2>
              <p className="mt-3 text-muted-foreground">
                {failed ? 'The list did not load, so there is nothing to show yet. ' : ''}
                <Link to={repoPath(repo, '/lab')} className="font-medium text-foreground underline underline-offset-4">Back to the list of experiments</Link>.
              </p>
            </>
          )}
        </div>
      )
    }
    const chip = chipOf(item)
    return (
      <div className={PANE} data-testid="lab-pane" data-experiment={item.id}>
        <BackToList repo={repo} />
        <p className="mt-2 flex items-center gap-2 text-sm text-muted-foreground md:mt-0">
          <span className="tabular-nums">Experiment {item.id}</span>
          <StateChip label={chip.label} kind={chip.kind} />
          <span className="ml-auto tabular-nums">{formatLabDate(item.updated)}</span>
        </p>
        <h2 ref={titleRef} tabIndex={-1} className={cn(PANE_TITLE, 'mt-3 md:mt-3')}>{item.question || `Experiment ${item.id}`}</h2>
        <p className="mt-3">{statusLine(item)}</p>
        <p className="text-muted-foreground tabular-nums">{costLine(item)}</p>
        <p className="mt-6 text-sm text-muted-foreground">Read the plan and the result with <code className="rounded bg-muted px-1 py-0.5 font-mono">mifal lab show {item.id}</code>.</p>
      </div>
    )
  },
)
