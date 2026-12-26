import { useState } from 'react'
import { AuthorNote } from '@/features/owner/AuthorNote'
import { Hint } from '@/components/hint'
import { useQuery } from '@tanstack/react-query'
import { ArrowRightIcon, Undo2Icon, ExternalLinkIcon, LayersIcon, MessageSquareIcon, MessageSquareReplyIcon, RotateCwIcon, SparklesIcon } from 'lucide-react'
import { AutonomyChip } from '@/features/autonomy/AutonomyChip'
import { StatusBadge } from '@/components/run-status'
import { Button, buttonVariants } from '@/components/ui/button'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { Skeleton } from '@/components/ui/skeleton'
import { AcceptancePanel } from '@/features/design/AcceptancePanel'
import { ReviewPanel } from '@/features/review/ReviewPanel'
import { MarkdownPreview } from '@/features/editor/inspector/MarkdownPreview'
import { api, qk } from '@/lib/api/client'
import { formatCost, formatDuration, formatRelative } from '@/lib/format-run'
import { useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { Labels } from './IssueCard'
import { NewTicketDialog } from './NewTicketDialog'
import { useBoardCtxOptional } from './context'
import { StackBadge, StackSection } from './stack'

/** Lightweight read-only issue view for cards that have no run yet (Backlog / Ready). */
export function IssuePreviewSheet({
  number, open, onOpenChange, canSend, onSend, onBackToTriage, onOpenRun,
}: {
  number: number
  open: boolean
  onOpenChange: (open: boolean) => void
  /** show "Send to Ready" (the card sits in Backlog) */
  canSend: boolean
  onSend: () => void
  /** show "Back to Triage" (the ticket has a board): removes the board, the ticket goes to the Triage page */
  onBackToTriage?: () => void
  onOpenRun: (ticket: string, seq: number) => void
}) {
  const repo = useRepoId()
  const board = useBoardCtxOptional()
  const [answering, setAnswering] = useState(false)
  const [editing, setEditing] = useState(false)
  const { data, isPending, isError, error, refetch, isFetching } = useQuery({
    queryKey: qk.issue(repo, number),
    queryFn: () => api.getIssue(repo, number),
    enabled: open,
  })
  // the issue's latest run is parked at a User review: offer the answer panel
  const latest = data?.runs.length ? data.runs.reduce((a, b) => (b.seq > a.seq ? b : a)) : null
  // the engine reads the body when a run starts, so a ticket is not edited while one is in progress
  const inProgress = latest?.status === 'running' || latest?.status === 'queued'
  const canEdit = data?.state === 'open' && !inProgress
  const waiting = latest?.status === 'waiting' && latest.waiting_step ? latest : null
  // Start stack queues the sub-tickets that are not running yet: count those, not every open one
  const startable = data?.sub_tickets?.filter((t) => t.state === 'open' && (t.stack_state === 'queued' || t.stack_state === 'waiting_blocker' || t.stack_state === 'waiting_slot')).length ?? 0
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent
        side="right"
        data-testid="issue-sheet"
        className="w-full gap-0 p-0 data-[side=right]:sm:max-w-xl"
      >
        <SheetHeader className="gap-1.5 border-b p-4 pr-12 sm:p-5 sm:pr-14">
          <p className="font-mono text-xs font-medium text-muted-foreground">#{number}{data && <> · {data.state}</>}</p>
          <SheetTitle className="text-base leading-snug font-semibold break-words" data-testid="issue-sheet-title">
            {data?.title ?? (isPending ? <Skeleton className="h-5 w-3/4" /> : `Issue #${number}`)}
          </SheetTitle>
          <SheetDescription className="sr-only">Issue details, comments and earlier runs</SheetDescription>
          {data && <AuthorNote writtenBy={data.written_by} />}
          {data && (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 pt-0.5 text-xs text-muted-foreground">
              <span>{data.author ?? 'unknown'} opened {formatRelative(data.created_at)}</span>
              {data.assignees.length > 0 && <span>Assigned to {data.assignees.map((a) => `@${a}`).join(', ')}</span>}
            </div>
          )}
          {data && <div className="flex pt-1"><AutonomyChip number={number} /></div>}
          {data && <Labels showStatus labels={data.labels} className="pt-1" />}
          {data && (data.blocked_by?.length ?? 0) > 0 && (
            <p data-testid="issue-sheet-blocked-by" className="flex flex-wrap items-center gap-x-1.5 pt-1 text-xs text-muted-foreground">
              <span className="font-medium text-status-warn-text">Blocked by</span>
              {data.blocked_by!.map((b) => (
                <Hint key={`${b.repo}#${b.number}`} text={b.title} focusable={false}>
                  <a href={b.url} target="_blank" rel="noreferrer noopener" className="font-mono hover:text-foreground hover:underline touch-target-inline">
                    {b.repo}#{b.number}
                  </a>
                </Hint>
              ))}
            </p>
          )}
        </SheetHeader>

        <div className="min-h-0 flex-1 overflow-y-auto p-4 sm:p-5">
          {isPending && (
            <div className="space-y-3" aria-busy="true" aria-label="Loading issue">
              <Skeleton className="h-4 w-full" />
              <Skeleton className="h-4 w-11/12" />
              <Skeleton className="h-4 w-2/3" />
            </div>
          )}
          {isError && (
            <div role="alert" className="flex flex-col items-start gap-3 rounded-lg bg-status-fail/8 p-4 text-sm ring-1 ring-status-fail/25 ring-inset">
              <p>Couldn’t load this issue. <span className="text-muted-foreground">{(error as Error).message}</span></p>
              <Button size="sm" variant="outline" onClick={() => refetch()} disabled={isFetching}><RotateCwIcon className={cn(isFetching && 'animate-spin')} /> Retry</Button>
            </div>
          )}
          {data && (
            <div className="flex flex-col gap-6">
              {data.parent != null && (
                <StackBadge cardNumber={data.number} on={data.parent} url={data.url.replace(/\/\d+$/, `/${data.parent}`)} label="in umbrella" />
              )}
              {data.umbrella && (
                <section aria-labelledby="stack-h" data-testid="issue-sheet-stack" className="flex flex-col gap-3">
                  <h3 id="stack-h" className="flex items-center gap-1.5 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                    <LayersIcon className="size-3.5" aria-hidden /> Sub-tickets
                  </h3>
                  {(data.sub_tickets?.length ?? 0) > 0 ? (
                    <StackSection
                      subTickets={data.sub_tickets!}
                      waitingForSlot={board?.waitingForSlot?.[String(number)] ?? 0}
                      onOpen={(n) => board?.openIssue?.(n)}
                    />
                  ) : (
                    <p className="text-sm text-muted-foreground">No sub-tickets yet.</p>
                  )}
                  {canSend && (
                    <p data-testid="issue-sheet-stack-note" className="text-xs text-muted-foreground">
                      {data.stack_enabled === false
                        ? 'Stacking is off for this umbrella (the repo setting or the mifal:no-stack label): each sub-ticket waits for its blockers to merge before it starts.'
                        : `Starts ${startable} queued or waiting sub-ticket${startable === 1 ? '' : 's'} in order. Each stacks on the one it depends on, so reviews run ahead of merges.`}
                    </p>
                  )}
                  {data.state === 'open' && <AcceptancePanel number={number} open={open} />}
                  {data.state === 'closed' && data.summary_url && (
                    <a href={data.summary_url} target="_blank" rel="noreferrer noopener" data-testid="issue-sheet-summary" className="inline-flex w-fit items-center gap-1 text-sm underline underline-offset-2 hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none">
                      <ExternalLinkIcon className="size-3.5" aria-hidden /> Summary comment
                    </a>
                  )}
                </section>
              )}
              {data.body.trim() ? <MarkdownPreview source={data.body} /> : <p className="text-sm text-muted-foreground italic">No description provided.</p>}

              {data.runs.length > 0 && (
                <section aria-labelledby="runs-h">
                  <h3 id="runs-h" className="mb-2 text-xs font-semibold tracking-wide text-muted-foreground uppercase">Earlier runs</h3>
                  <ul className="divide-y rounded-lg border">
                    {data.runs.map((r) => (
                      <li key={`${r.ticket}/${r.seq}`}>
                        <button
                          type="button"
                          onClick={() => onOpenRun(r.ticket, r.seq)}
                          className="flex min-h-11 w-full items-center gap-3 px-3 py-2 text-left text-sm outline-none hover:bg-muted/60 focus-visible:bg-muted"
                        >
                          <span className="font-mono text-xs text-muted-foreground">run {r.seq}</span>
                          <StatusBadge status={r.status} />
                          <span className="ml-auto text-xs text-muted-foreground tabular-nums">{formatDuration(r.duration_ms)} · {formatCost(r.cost_usd)}</span>
                          <ArrowRightIcon className="size-3.5 text-muted-foreground" aria-hidden />
                        </button>
                      </li>
                    ))}
                  </ul>
                </section>
              )}

              {data.comments.length > 0 && (
                <section aria-labelledby="comments-h">
                  <h3 id="comments-h" className="mb-2 flex items-center gap-1.5 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                    <MessageSquareIcon className="size-3.5" /> Comments · {data.comments.length}
                  </h3>
                  <ul className="flex flex-col gap-3">
                    {data.comments.map((c, i) => (
                      <li key={i} className="rounded-lg border bg-muted/30 p-3">
                        <p className="mb-1.5 text-xs text-muted-foreground"><span className="font-medium text-foreground/80">{c.author ?? 'unknown'}</span> · {formatRelative(c.created_at)}</p>
                        <MarkdownPreview source={c.body} />
                      </li>
                    ))}
                  </ul>
                </section>
              )}
            </div>
          )}
        </div>

        {waiting && (
          <ReviewPanel
            open={answering}
            onOpenChange={setAnswering}
            number={number}
            ticket={waiting.ticket}
            seq={waiting.seq}
            stepId={waiting.waiting_step!}
            title={data?.title}
          />
        )}
        <div className="flex flex-col-reverse gap-2 border-t p-4 sm:flex-row sm:flex-wrap sm:justify-end sm:p-4">
          <a
            href={data?.url ?? '#'}
            target="_blank"
            rel="noreferrer noopener"
            aria-disabled={!data}
            className={cn(buttonVariants({ variant: 'outline' }), 'max-md:h-11', !data && 'pointer-events-none opacity-50')}
          >
            <ExternalLinkIcon /> Open on GitHub
          </a>
          {canEdit && (
            <Button variant="outline" className="max-md:h-11" data-testid="issue-sheet-edit" onClick={() => setEditing(true)}>
              <SparklesIcon /> Edit with planner
            </Button>
          )}
          {waiting && (
            <Button className="max-md:h-11" data-testid="issue-sheet-answer" onClick={() => setAnswering(true)}>
              <MessageSquareReplyIcon /> Answer
            </Button>
          )}
          {onBackToTriage && (
            <div className="flex flex-col gap-1">
              <Button variant="outline" className="max-md:h-11" data-testid="issue-sheet-triage" onClick={onBackToTriage} aria-describedby="issue-sheet-triage-hint">
                <Undo2Icon /> Back to Triage
              </Button>
              <p id="issue-sheet-triage-hint" className="text-xs text-muted-foreground" data-testid="issue-sheet-triage-hint">Removes the board; the ticket goes to the Triage page.</p>
            </div>
          )}
          {canSend && (
            <Button className="max-md:h-11" data-testid="issue-sheet-send" onClick={onSend}>
              <ArrowRightIcon /> {data?.umbrella ? 'Start stack' : 'Send to Ready'}
            </Button>
          )}
        </div>
      </SheetContent>
      {data && <NewTicketDialog open={editing} onOpenChange={setEditing} issue={data} />}
    </Sheet>
  )
}
