import { Hint } from '@/components/hint'
import { ExternalLinkIcon, GitMergeIcon, GitPullRequestClosedIcon, GitPullRequestIcon } from 'lucide-react'
import { Link } from 'react-router'
import { StatusBadge, StatusIcon } from '@/components/run-status'
import { Button } from '@/components/ui/button'
import { Drawer, DrawerContent, DrawerDescription, DrawerHeader, DrawerTitle } from '@/components/ui/drawer'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import type { DashLane, DashPr, DashRun } from '@/lib/api/types'
import { elapsedMs, formatCost, formatDuration, formatTokens } from '@/lib/format-run'
import { reasonTitle } from '@/features/runs/lib/model'
import { repoPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { fmtDateTime, laneTicket, runSpan } from './lib/layout'
import { BoardChip, KindIcon, kindInfo, laneLabel, roleColor, roleLabel } from './style'

export const runHref = (lane: Pick<DashLane, 'repo' | 'key'>, seq: number) => repoPath(lane.repo, `/runs/${encodeURIComponent(laneTicket(lane))}/${seq}`)

const isHttp = (u: string) => /^https?:\/\//i.test(u)

function PrBadge({ pr }: { pr: DashPr }) {
  const merged = pr.state === 'merged'
  const closed = pr.state === 'closed'
  const Icon = merged ? GitMergeIcon : closed ? GitPullRequestClosedIcon : GitPullRequestIcon
  return (
    <a
      href={isHttp(pr.url) ? pr.url : undefined}
      target="_blank"
      rel="noreferrer"
      data-testid="drawer-pr"
      className="inline-flex items-center gap-2 rounded-md text-sm font-medium underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
    >
      <Icon aria-hidden className="size-4" />
      PR #{pr.number}
      <span
        data-testid="drawer-pr-state"
        className={cn(
          'rounded-full px-2 py-0.5 text-[11px] font-medium no-underline ring-1 ring-inset',
          merged ? 'bg-brand/12 text-brand ring-brand/30' : closed ? 'bg-status-fail/12 text-status-fail-text ring-status-fail/25' : 'bg-status-ok/12 text-status-ok-text ring-status-ok/25',
        )}
      >
        {merged ? 'Merged' : closed ? 'Closed' : pr.state === 'open' ? 'Open' : 'Unknown'}
      </span>
      <ExternalLinkIcon aria-hidden className="size-3 text-muted-foreground" />
    </a>
  )
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-1.5 text-sm">
      <dt className="shrink-0 text-muted-foreground">{label}</dt>
      <dd className="min-w-0 text-right tabular-nums">{children}</dd>
    </div>
  )
}

/** Everything about one run, shared by the side sheet and the mobile bottom sheet. */
export function RunDetails({ lane, run, now, onSelectRun }: { lane: DashLane; run: DashRun; now: number; onSelectRun: (seq: number) => void }) {
  const [start, end] = runSpan(run, now)
  const open = run.status === 'running' || run.status === 'queued' || run.status === 'waiting'
  const tk = run.tokens
  const others = lane.runs.filter((r) => r.seq !== run.seq)
  // start / join / end only mark the graph; the strip lists the steps that did work
  const steps = run.steps.filter((s) => s.node_type !== 'start' && s.node_type !== 'join' && s.node_type !== 'end')
  return (
    <div className="flex flex-col gap-5" data-testid="run-drawer-body">
      <div className="flex flex-wrap items-center gap-2">
        <StatusBadge status={run.status} />
        <span className="inline-flex h-6 items-center gap-1.5 rounded-full bg-muted px-2 text-xs font-medium text-muted-foreground"><KindIcon run={run} /> {kindInfo(run).label}</span>
        <BoardChip lane={lane} />
      </div>

      {run.error_reason && (
        <div role="alert" data-testid="drawer-error" className="rounded-lg border border-status-fail/30 bg-status-fail/8 p-3 text-sm">
          <div className="font-medium text-status-fail-text">{reasonTitle(run.error_reason)}</div>
          <div className="mt-0.5 break-words text-xs text-muted-foreground">{run.error_reason}</div>
        </div>
      )}

      <dl className="divide-y">
        <Row label="Started">{fmtDateTime(run.started_at ?? run.created_at)}</Row>
        <Row label={open ? 'Ends' : 'Finished'}>{open ? 'still going' : fmtDateTime(run.finished_at)}</Row>
        <Row label="Duration">{formatDuration(run.finished_at ? (run.duration_ms ?? end - start - run.waited_ms) : Math.max(0, end - start - run.waited_ms))}</Row>
        <Row label="Waited for you">{run.waited_ms > 0 ? formatDuration(run.waited_ms) : '—'}</Row>
        {run.release && <Row label="Release"><span className="font-mono" data-testid="drawer-release">{run.release}</span></Row>}
        <Row label="Cost">{formatCost(run.cost_usd)}{run.billing === 'subscription' && <span className="ml-1.5 text-xs text-muted-foreground">subscription</span>}</Row>
        <Row label="Tokens">
          <Hint text={`input ${tk.input} · output ${tk.output} · cache write ${tk.cache_write} · cache read ${tk.cache_read}`}><span>
            {formatTokens(tk.input + tk.output + tk.cache_read + tk.cache_write)}
          </span></Hint>
          <span className="block text-xs text-muted-foreground">in {formatTokens(tk.input)} · out {formatTokens(tk.output)} · cache write {formatTokens(tk.cache_write)} · read {formatTokens(tk.cache_read)}</span>
        </Row>
      </dl>

      {run.pr && <PrBadge pr={run.pr} />}

      <section aria-label="Steps">
        <h3 className="mb-2 text-xs font-medium text-muted-foreground">Steps</h3>
        {steps.length === 0 ? (
          <p className="text-sm text-muted-foreground">No steps recorded.</p>
        ) : (
          <ol data-testid="drawer-steps" className="flex flex-col gap-1">
            {steps.map((s) => (
              <li key={s.id} className="flex items-center gap-2 text-sm">
                <span aria-hidden className={cn('h-4 w-1 shrink-0 rounded-full', roleColor(s.role, s.node_type))} />
                <span className="min-w-0 flex-1 truncate capitalize">{roleLabel(s.role, s.node_type)}</span>
                <StatusIcon status={s.status} className="size-3.5" />
                <span className="w-14 text-right text-xs text-muted-foreground tabular-nums">{s.started_at ? formatDuration(elapsedMs(s.started_at, s.finished_at, now)) : '—'}</span>
              </li>
            ))}
          </ol>
        )}
      </section>

      {others.length > 0 && (
        <section aria-label="Other runs of this ticket">
          <h3 className="mb-2 text-xs font-medium text-muted-foreground">Other runs of this ticket</h3>
          <ul data-testid="drawer-others" className="flex flex-col gap-1">
            {others.map((r) => (
              <li key={r.seq}>
                <button type="button" onClick={() => onSelectRun(r.seq)} className="flex min-h-9 w-full items-center gap-2 rounded-md px-2 text-left text-sm outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring">
                  <StatusIcon status={r.status} />
                  <span className="tabular-nums">Run {r.seq}</span>
                  <span className="text-xs text-muted-foreground">{kindInfo(r).label}</span>
                  <span className="ml-auto text-xs text-muted-foreground tabular-nums">{formatDuration(r.duration_ms)} · {formatCost(r.cost_usd)}</span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}

export interface RunDrawerProps {
  lane: DashLane | null
  run: DashRun | null
  now: number
  mobile: boolean
  onClose: () => void
  onSelectRun: (seq: number) => void
}

/** Right-hand sheet on desktop, bottom sheet on mobile. Esc closes; the selection lives in the URL. */
export function RunDrawer({ lane, run, now, mobile, onClose, onSelectRun }: RunDrawerProps) {
  const open = !!lane && !!run
  const title = lane && run ? `${laneLabel(lane)} · run ${run.seq}` : 'Run'
  const desc = lane?.title ?? ''
  const body = lane && run && (
    <>
      <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-4"><RunDetails lane={lane} run={run} now={now} onSelectRun={onSelectRun} /></div>
      <div className="flex shrink-0 gap-2 border-t p-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
        <Button className="flex-1 max-md:h-11" render={<Link to={runHref(lane, run.seq)} data-testid="drawer-open-run" />}>
          Open run <ExternalLinkIcon />
        </Button>
      </div>
    </>
  )
  if (mobile) {
    return (
      <Drawer open={open} onOpenChange={(o) => !o && onClose()} showSwipeHandle>
        <DrawerContent data-testid="run-drawer" className="max-h-[85dvh]">
          <DrawerHeader className="pt-2 text-left">
            <DrawerTitle className="text-base">{title}</DrawerTitle>
            <DrawerDescription className="truncate">{desc}</DrawerDescription>
          </DrawerHeader>
          {body}
        </DrawerContent>
      </Drawer>
    )
  }
  return (
    <Sheet open={open} onOpenChange={(o) => !o && onClose()}>
      <SheetContent data-testid="run-drawer" className="gap-0 sm:max-w-md">
        <SheetHeader className="pr-12">
          <SheetTitle>{title}</SheetTitle>
          <SheetDescription className="truncate">{desc}</SheetDescription>
        </SheetHeader>
        {body}
      </SheetContent>
    </Sheet>
  )
}
