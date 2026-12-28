import { ArrowLeftIcon } from 'lucide-react'
import { forwardRef, useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { toast } from 'sonner'
import { Skeleton } from '@/components/ui/skeleton'
import { HttpError } from '@/lib/api/client'
import { formatCost } from '@/lib/format-run'
import type { LabDecided, LabDecision, LabExperimentDetail, LabListItem } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { ErrorBox } from './ErrorBox'
import { ExperimentTimeline } from './ExperimentTimeline'
import { ExportButton, ExportError, useExportPdf } from './ExportPdf'
import { useApproveExperiment, useDecideExperiment, useExperiment, useStopExperiment, useSubmitExperiment } from './hooks'
import { chipOf } from './lib'
import { usePrint } from './print'
import { RunningError } from './RunningError'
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

/** Five rows of two bones in place of the timeline (R81). */
function TimelineBones() {
  return (
    <div aria-busy="true" aria-label="Loading the experiment" data-testid="lab-timeline-loading" className="mt-6 border-y">
      {[['w-[85%]', 'w-1/3'], ['w-2/3', 'w-1/3'], ['w-3/4', 'w-1/3'], ['w-[85%]', 'w-1/3'], ['w-2/3', 'w-1/3']].map(([long, short], i) => (
        <div key={i} className={cn('grid gap-2 py-4', i > 0 && 'border-t')}>
          <Skeleton className={cn('h-4', long)} /><Skeleton className={cn('h-4', short)} />
        </div>
      ))}
    </div>
  )
}

const HINT_NOTHING_SPENT = 'Nothing was approved and nothing was spent. Try again.'

/**
 * The reading pane of one experiment: its header from the list row at once, then the timeline of Question, Plan, Approval, Run and
 * Verdict from the experiment's own read. A draft moves to approval, a waiting experiment is approved in a second step (R49); a running
 * or paused one shows its progress and can be stopped with a reason (#1420). The result of an ended experiment is #1421; a stopped one is #1422.
 */
export const ExperimentPane = forwardRef<HTMLHeadingElement, { repo: string; id: string; item: LabListItem | undefined; items: LabListItem[] | undefined }>(
  function ExperimentPane({ repo, id, item, items }, forwardedRef) {
    const num = /^\d+$/.test(id) ? Number(id) : null
    const q = useExperiment(repo, id, item?.updated)
    const submit = useSubmitExperiment(repo, num ?? 0)
    const approve = useApproveExperiment(repo, num ?? 0)
    const decide = useDecideExperiment(repo, num ?? 0)
    const stop = useStopExperiment(repo, num ?? 0)
    const exporting = useExportPdf(repo, num ?? 0)
    const print = usePrint()
    const navigate = useNavigate()
    const [notice, setNotice] = useState('')
    const title = useRef<HTMLHeadingElement | null>(null)
    const setTitle = (node: HTMLHeadingElement | null) => {
      title.current = node
      if (typeof forwardedRef === 'function') forwardedRef(node)
      else if (forwardedRef) forwardedRef.current = node
    }

    // after a move: the notice is under the title; the page goes up and the title takes the focus
    useEffect(() => {
      if (!notice) return
      window.scrollTo(0, 0)
      title.current?.focus({ preventScroll: true })
    }, [notice])

    const e: LabExperimentDetail | undefined = q.data
    const head = e ?? item
    const notFound = q.error instanceof HttpError && q.error.status === 404
    const retry = () => void q.refetch()
    // "Ended" is read from the experiment, or from the list row until it is read
    const ended = (e ?? item)?.state === 'counted' || (e ?? item)?.state === 'decided'
    // an Explore has no verdict (#1464): its report is read with `mifal lab show`, so a missing verdict is no failed read
    const resultFailed = ended && !notFound && (e ? e.mode === 'trial' && (!e.verdict || !e.result) : q.isError)

    if (!head) {
      const loading = num !== null && !q.isError
      return (
        <div className={PANE} data-testid="lab-pane" aria-busy={loading || undefined}>
          {print ? null : <BackToList repo={repo} />}
          {loading ? (
            <div aria-label="Loading the experiment" className="mt-2 grid gap-3 md:mt-0">
              <Skeleton className="h-6 w-2/3" /><Skeleton className="h-4 w-1/3" />
            </div>
          ) : (
            <>
              <h2 ref={setTitle} tabIndex={-1} className={PANE_TITLE}>{num === null || notFound ? `There is no experiment ${id}` : 'The experiment could not be loaded'}</h2>
              {num !== null && !notFound ? <ErrorBox className="mt-4" title="This experiment could not be loaded." message={q.error?.message ?? ''} onRetry={retry} retrying={q.isFetching} /> : null}
              <p className="mt-3 text-muted-foreground">
                <Link to={repoPath(repo, '/lab')} className="font-medium text-foreground underline underline-offset-4">Back to the list of experiments</Link>.
              </p>
            </>
          )}
        </div>
      )
    }

    const chip = chipOf(head)
    const amount = head.budget_usd == null ? '' : formatCost(head.budget_usd)
    // a refused move after the experiment went on (approved, decided or stopped meanwhile) shows under the title; the move's own box is gone by then
    const live = e?.state === 'running' || e?.state === 'paused'
    const stopMoved = stop.error && e && !live ? stop.error.message : ''
    const moved = stopMoved
      || (approve.error && e && e.state !== 'waiting' ? approve.error.message
        : submit.error && e && e.state !== 'draft' ? submit.error.message
          : decide.error && e && e.state !== 'counted' ? decide.error.message : '')

    const onMove = () => {
      submit.mutate(undefined, { onSuccess: () => setNotice('Moved to approval. Nothing is spent until you sign.') })
    }
    const onApprove = () => {
      submit.reset()
      approve.mutate(undefined, { onSuccess: (d) => setNotice(`Approved up to ${d.budget_usd == null ? amount : formatCost(d.budget_usd)}. The plan is locked.`) })
    }
    const onDecide = (decision: LabDecision, note: string) => {
      decide.mutate({ decision, note }, {
        onSuccess: (d) => setNotice(['Decision saved.', ...((d as LabDecided).warnings ?? [])].join(' ')),
      })
    }
    const onStop = (reason: string) => {
      stop.mutate(reason, { onSuccess: () => setNotice('Experiment stopped. There is no verdict.') })
    }
    const onNotNow = () => {
      toast('Still waiting for you. Nothing was spent.')
      void navigate(repoPath(repo, '/lab'))
    }

    return (
      <div className={PANE} data-testid="lab-pane" data-experiment={head.id}>
        {print ? null : <BackToList repo={repo} />}
        <p className={cn('flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-muted-foreground', !print && 'mt-2 md:mt-0')}>
          <span className="tabular-nums">Experiment {head.id}</span>
          <StateChip label={chip.label} kind={chip.kind} />
          {print ? (
            head.replicates != null ? <span>Repeats experiment {head.replicates}</span> : null
          ) : !notFound && num !== null ? <ExportButton exporting={exporting} /> : null}
          {!print && head.replicates != null ? (
            <Link data-action="open-experiment" to={repoPath(repo, `/lab/${head.replicates}`)} className="inline-flex items-center text-primary underline underline-offset-4 outline-none focus-visible:ring-3 focus-visible:ring-ring/50 max-md:w-full">
              Repeats experiment {head.replicates}
            </Link>
          ) : null}
        </p>
        <h2 ref={setTitle} tabIndex={-1} className={cn(PANE_TITLE, 'mt-3 text-2xl md:mt-3')}>{head.question || `Experiment ${head.id}`}</h2>
        {print || notFound || num === null ? null : <ExportError exporting={exporting} />}
        {notice && !print ? <p role="status" data-testid="lab-notice" className="mt-3 rounded-md bg-muted px-3 py-2 text-sm">{notice}</p> : null}
        {moved && !print ? <p role="alert" data-testid="lab-moved-error" className="mt-3 font-mono text-xs break-words text-destructive [overflow-wrap:anywhere]">{moved}</p> : null}
        {resultFailed ? (
          <ErrorBox
            className="mt-6"
            title="The result could not be loaded."
            hint="The result is kept on disk. Try again in a moment."
            message={q.error?.message ?? 'error: the server sent no result'}
            onRetry={retry}
            retrying={q.isFetching}
          />
        ) : e ? (
          <ExperimentTimeline
            e={e}
            moves={{
              repo, items, onMove, onNotNow, onApprove,
              moving: submit.isPending, moveError: submit.error?.message ?? '',
              approving: approve.isPending, approveError: approve.error && e.state === 'waiting' ? approve.error.message : '',
              decide: { onSave: onDecide, pending: decide.isPending, error: decide.error && e.state === 'counted' ? decide.error.message : '' },
              onStop, stopping: stop.isPending, stopError: stop.error && live ? stop.error.message : '',
            }}
          />
        ) : q.isError && !notFound && (head.state === 'running' || head.state === 'paused') && head.id === num ? (
          <RunningError item={head as LabListItem} message={q.error?.message ?? ''} onRetry={retry} retrying={q.isFetching} />
        ) : q.isError && !notFound ? (
          <ErrorBox
            className="mt-6"
            title="This experiment could not be loaded."
            hint={head.state === 'draft' || head.state === 'waiting' ? HINT_NOTHING_SPENT : undefined}
            message={q.error?.message ?? ''}
            onRetry={retry}
            retrying={q.isFetching}
          />
        ) : notFound ? (
          <p className="mt-6 text-muted-foreground">There is no experiment {head.id} any more.</p>
        ) : (
          <TimelineBones />
        )}
      </div>
    )
  },
)
