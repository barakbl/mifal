// The design studio at /r/:repo/design/:issue: the stage, the run budget, a canvas for demos and "Close design".
import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate, useParams } from 'react-router'
import { CircleAlertIcon, FlagIcon, Loader2Icon, PaletteIcon, WalletIcon, XIcon } from 'lucide-react'
import NotFound from '@/app/NotFound'
import { SiteHeader } from '@/components/site-header'
import {
  Breadcrumb, BreadcrumbItem, BreadcrumbLink, BreadcrumbList, BreadcrumbPage, BreadcrumbSeparator,
} from '@/components/ui/breadcrumb'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { usePageTitle } from '@/hooks/use-page-title'
import { HttpError, qk } from '@/lib/api/client'
import type { StudioState } from '@/lib/api/types'
import { formatCost } from '@/lib/format-run'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { BriefPanel } from './BriefPanel'
import { OpenQuestions } from './OpenQuestions'
import { unansweredCount } from './questions'
import { OverflowMenu } from './OverflowMenu'
import { Canvas } from './Canvas'
import { FinishDialog } from './FinishDialog'
import { useBrief, useCloseDesign, useDesign, useFinishGate, useOptionsPlan, useRaiseBudget } from './hooks'

/** What the budget meter shows: share used (0..1), and the tone it is drawn in. */
export function budgetMeter(s: Pick<StudioState, 'budget_usd' | 'spent_usd' | 'paused'>): { share: number; tone: 'ok' | 'warn' | 'fail' } {
  const share = s.budget_usd > 0 ? Math.min(1, s.spent_usd / s.budget_usd) : 1
  return { share, tone: s.paused ? 'fail' : share >= 0.8 ? 'warn' : 'ok' }
}

const TONE: Record<'ok' | 'warn' | 'fail', string> = {
  ok: 'bg-status-ok', warn: 'bg-status-warn', fail: 'bg-status-fail',
}

function RaiseBudgetDialog({ open, onOpenChange, number, current }: {
  open: boolean; onOpenChange: (o: boolean) => void; number: number; current: number
}) {
  const raise = useRaiseBudget(number)
  const [value, setValue] = useState(String(current + 10))
  const usd = Number(value)
  const valid = Number.isFinite(usd) && usd > current
  return (
    <Dialog open={open} onOpenChange={(o) => { onOpenChange(o); if (o) setValue(String(current + 10)) }}>
      <DialogContent data-testid="raise-budget-dialog">
        <DialogHeader>
          <DialogTitle>Raise the run budget</DialogTitle>
          <DialogDescription>
            Studio jobs are counted against it. It is now {formatCost(current)}; the new budget replaces it and can only be higher.
          </DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-1.5">
          <label htmlFor="budget-usd" className="text-sm font-medium">New budget (USD)</label>
          <Input
            id="budget-usd" data-testid="budget-input" type="number" inputMode="decimal" min={current} step="1"
            value={value} onChange={(e) => { setValue(e.target.value); raise.reset() }} className="max-md:h-11"
          />
          {raise.isError && (
            <p role="alert" className="text-sm text-status-fail">{raise.error instanceof Error ? raise.error.message : 'Could not raise the budget'}</p>
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" className="max-md:h-11" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button
            className="max-md:h-11" data-testid="budget-confirm" disabled={!valid || raise.isPending}
            onClick={() => raise.mutate(usd, { onSuccess: () => onOpenChange(false) })}
          >
            Raise budget
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function CloseDesignDialog({ open, onOpenChange, number, onClosed }: {
  open: boolean; onOpenChange: (o: boolean) => void; number: number; onClosed: () => void
}) {
  const close = useCloseDesign(number, onClosed)
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent data-testid="close-design-dialog">
        <DialogHeader>
          <DialogTitle>Close design</DialogTitle>
          <DialogDescription>
            Ends the run and closes #{number}. Nothing is created: no tickets, no pull request. The demos stay in the run folder.
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button variant="outline" className="max-md:h-11" onClick={() => onOpenChange(false)}>Keep designing</Button>
          <Button variant="destructive" className="max-md:h-11" data-testid="close-design-confirm" disabled={close.isPending} onClick={() => close.mutate()}>
            Close design
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/**
 * "Finish design": enabled only when the latest version has a complete review and every blocking finding is decided (the
 * server's finish gate; non-blocking ones are carried into the tickets, and the count is shown under the button). What blocks it is listed under the button. It opens the split editor (FinishDialog).
 */
function FinishDesign({ number, option, open, setOpen, onDone }: {
  number: number; option: string; open: boolean; setOpen: (o: boolean) => void; onDone: () => void
}) {
  const gate = useFinishGate(number, option)
  const can = gate.data?.can_finish === true
  const blockers = gate.data?.blockers ?? []
  // a refetch while the button is off, on first load or right after a decision (which invalidates the gate query): say so
  // instead of showing stale blockers as if final. The silent 5 s poll is not shown, so the header does not blink.
  const qc = useQueryClient()
  const repo = useRepoId()
  const invalidated = qc.getQueryState(qk.finishGate(repo, number, option))?.isInvalidated === true
  const checking = gate.isFetching && !can && (gate.isLoading || invalidated)
  return (
    <div className="max-md:w-full">
      <Button
        className="max-md:h-11 max-md:w-full" data-testid="finish-design" disabled={!can} aria-busy={checking} aria-describedby="finish-blockers"
        onClick={() => setOpen(true)}
      >
        <FlagIcon /> Finish design
      </Button>
      <p role="status" data-testid="finish-checking" hidden={!checking} className="mt-1 flex items-center gap-1.5 text-xs text-muted-foreground">
        {checking && <><Loader2Icon className="size-3 animate-spin" aria-hidden />Checking…</>}
      </p>
      <ul id="finish-blockers" data-testid="finish-blockers" className={`mt-1 space-y-0.5 text-xs text-muted-foreground md:max-w-64${checking ? ' opacity-50' : ''}`}>
        {!can && blockers.map((b) => <li key={b}>{b}</li>)}
      </ul>
      {can && (gate.data?.carried ?? 0) > 0 && (
        <p data-testid="finish-carried" className="mt-1 text-xs text-muted-foreground md:max-w-64">
          {gate.data?.carried} non-blocking finding{gate.data?.carried === 1 ? '' : 's'} will be carried into the tickets.
        </p>
      )}
      <FinishDialog open={open} onOpenChange={setOpen} number={number} option={option} onDone={onDone} />
    </div>
  )
}

/** The no-UI path: the brief says no UI, so there is no demo and no review: the approved brief goes straight to tickets. */
function SplitIntoTickets({ number, approved, unanswered, open, setOpen, onDone }: {
  number: number; approved: boolean; unanswered: number; open: boolean; setOpen: (o: boolean) => void; onDone: () => void
}) {
  return (
    <div className="max-md:w-full">
      <Button className="max-md:h-11 max-md:w-full" data-testid="split-into-tickets" disabled={!approved || unanswered > 0} onClick={() => setOpen(true)}>
        <FlagIcon /> Split into tickets
      </Button>
      {!approved && <p data-testid="finish-blockers" className="mt-1 text-xs text-muted-foreground md:max-w-64">Approve the brief first.</p>}
      {approved && unanswered > 0 && (
        <p data-testid="finish-blockers" className="mt-1 text-sm text-status-warn-text md:max-w-64">
          <a href="#open-questions" data-testid="finish-blockers-link" className="underline underline-offset-2">
            {unanswered} open question{unanswered === 1 ? ' is' : 's are'} unanswered
          </a>: answer each, or set it to &quot;Coder decides&quot;.
        </p>
      )}
      <FinishDialog open={open} onOpenChange={setOpen} number={number} option="a" onDone={onDone} />
    </div>
  )
}

export default function DesignStudioPage() {
  const { issue = '' } = useParams()
  const number = Number(issue)
  const repo = useRepoId()
  const navigate = useNavigate()
  const valid = Number.isInteger(number) && number > 0
  const design = useDesign(number, valid)
  const [raising, setRaising] = useState(false)
  const [closing, setClosing] = useState(false)
  // finishing ends the run, so the page stops being "parked": the dialog with its result (the docs PR, the tickets) stays up
  const [finishing, setFinishing] = useState(false)
  const brief = useBrief(number, valid && design.data?.status === 'waiting')
  const plan = useOptionsPlan(number, valid && design.data?.status === 'waiting')
  usePageTitle(valid ? [`#${number} design`, design.data?.stage ?? null] : ['Not found'])
  if (!valid) return <NotFound />
  if (design.error instanceof HttpError && design.error.status === 404) return <NotFound />
  const s = design.data
  const meter = s ? budgetMeter(s) : null
  const parked = s?.status === 'waiting'
  // Finish works on the picked option (with several options in the round), else on the only one that has a version
  const builtIds = (s?.options ?? []).filter((o) => o.versions.length > 0).map((o) => o.id)
  const picked = plan.data?.picked ?? null
  const gateOption = picked && builtIds.includes(picked) ? picked : builtIds.length === 1 ? builtIds[0] : null
  const needsPick = builtIds.length > 1 && gateOption === null && !plan.isPending
  const noUi = brief.data?.has_ui === false
  return (
    <div className="min-h-dvh bg-background">
      <SiteHeader />
      <main className="mx-auto w-full max-w-6xl space-y-4 px-4 py-5 sm:px-6">
        <Breadcrumb>
          <BreadcrumbList>
            <BreadcrumbItem><BreadcrumbLink render={<Link to={repoPath(repo)} />}>Board</BreadcrumbLink></BreadcrumbItem>
            <BreadcrumbSeparator />
            <BreadcrumbItem><BreadcrumbPage>#{number} design</BreadcrumbPage></BreadcrumbItem>
          </BreadcrumbList>
        </Breadcrumb>

        <div className="flex flex-wrap items-center gap-3">
          <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-brand/12 text-brand"><PaletteIcon className="size-4.5" aria-hidden /></span>
          <div className="min-w-0 flex-1">
            <h1 className="truncate text-lg font-semibold" data-testid="design-title">Design studio · #{number}</h1>
            <p className="text-sm text-muted-foreground" data-testid="design-stage">
              {s ? (parked ? `Stage: ${s.stage}` : `Run ${s.status}`) : design.isError ? 'Could not load' : 'Loading…'}
            </p>
          </div>
          {parked && (
            <Button variant="outline" className="max-md:hidden" data-testid="close-design" onClick={() => setClosing(true)}>
              <XIcon /> Close design
            </Button>
          )}
          {parked && (
            <OverflowMenu
              label="Design actions"
              items={[
                { id: 'close-design', label: 'Close design', icon: <XIcon />, destructive: true, onSelect: () => setClosing(true) },
                ...(s ? [{ id: 'raise-budget', label: 'Raise budget', icon: <WalletIcon />, onSelect: () => setRaising(true) }] : []),
              ]}
            />
          )}
          {(parked || finishing) && !noUi && gateOption && (
            <FinishDesign number={number} option={gateOption} open={finishing} setOpen={setFinishing} onDone={() => navigate(repoPath(repo))} />
          )}
          {parked && !noUi && needsPick && (
            <div className="max-md:w-full">
              <Button className="max-md:h-11 max-md:w-full" data-testid="finish-design" disabled>
                <FlagIcon /> Finish design
              </Button>
              <p data-testid="finish-blockers" className="mt-1 text-xs text-muted-foreground md:max-w-64">Pick an option first.</p>
            </div>
          )}
          {(parked || finishing) && noUi && (
            <SplitIntoTickets number={number} approved={brief.data?.approved === true} unanswered={unansweredCount(brief.data?.markdown ?? '')} open={finishing} setOpen={setFinishing} onDone={() => navigate(repoPath(repo))} />
          )}
        </div>

        {s && meter && (
          <div
            data-testid="budget-chip" role="status" aria-label="Run budget"
            className="sticky top-14 z-20 -mx-4 flex items-center gap-2 border-b bg-background/90 px-4 py-1.5 text-xs backdrop-blur md:hidden"
          >
            <WalletIcon className="size-3.5 text-muted-foreground" aria-hidden />
            <span className="tabular-nums">{formatCost(s.spent_usd)} of {formatCost(s.budget_usd)}</span>
            <span className={cn('size-2 rounded-full', TONE[meter.tone])} aria-hidden />
            {s.paused && <span className="font-medium text-status-fail-text">Paused</span>}
            {s.jobs.some((j) => j.status === 'running') && (
              <span className="ml-auto inline-flex items-center gap-1 text-muted-foreground"><Loader2Icon className="size-3 animate-spin text-brand" aria-hidden /> Working</span>
            )}
          </div>
        )}

        {s && meter && (
          <section
            aria-label="Run budget" data-testid="design-budget"
            className={cn('rounded-xl border bg-card p-3.5 sm:p-4', s.jobs.some((j) => j.status === 'running') && 'md:sticky md:top-14 md:z-20')}
          >
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              <WalletIcon className="size-4 text-muted-foreground" aria-hidden />
              <p className="text-sm font-medium tabular-nums" data-testid="budget-text">
                {formatCost(s.spent_usd)} of {formatCost(s.budget_usd)}
              </p>
              <span className="text-xs text-muted-foreground tabular-nums">{s.jobs.length} {s.jobs.length === 1 ? 'job' : 'jobs'}</span>
              {parked && (
                <Button variant="outline" size="sm" className="ml-auto max-md:hidden" data-testid="raise-budget" onClick={() => setRaising(true)}>
                  Raise budget
                </Button>
              )}
            </div>
            <div
              role="progressbar" aria-label="Run budget used" aria-valuemin={0} aria-valuemax={s.budget_usd} aria-valuenow={s.spent_usd}
              className="mt-2.5 h-2 overflow-hidden rounded-full bg-muted"
            >
              <div className={cn('h-full rounded-full transition-[width]', TONE[meter.tone])} style={{ width: `${Math.round(meter.share * 100)}%` }} />
            </div>
            {s.paused && parked && (
              <p role="alert" data-testid="design-paused" className="mt-2.5 flex items-start gap-2 text-sm text-status-fail-text">
                <CircleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden />
                The run budget is used up, so the studio is paused. Raise it to go on.
              </p>
            )}
            {s.paused && parked && (
              <Button className="mt-2.5 w-full md:hidden max-md:h-11" data-testid="raise-budget-inline" onClick={() => setRaising(true)}>
                <WalletIcon /> Raise budget
              </Button>
            )}
          </section>
        )}

        {parked && <BriefPanel number={number} title={s?.title ?? ''} body={s?.body ?? ''} />}
        {parked && <OpenQuestions number={number} />}

        {!s && design.isError ? (
          <div role="alert" data-testid="design-error" className="flex flex-wrap items-center gap-3 rounded-xl border border-status-fail-text/30 p-4 text-sm text-status-fail-text">
            <CircleAlertIcon className="size-4 shrink-0" aria-hidden />
            <span className="min-w-0 flex-1">{design.error instanceof Error ? design.error.message : 'Could not load the design studio.'}</span>
            <Button variant="outline" size="sm" className="max-md:h-11" onClick={() => void design.refetch()}>Retry</Button>
          </div>
        ) : s ? <Canvas number={number} state={s} /> : <div className="min-h-[22rem] animate-pulse rounded-xl bg-muted/40" aria-busy="true" />}
      </main>
      {s && <RaiseBudgetDialog open={raising} onOpenChange={setRaising} number={number} current={s.budget_usd} />}
      <CloseDesignDialog open={closing} onOpenChange={setClosing} number={number} onClosed={() => navigate(repoPath(repo))} />
    </div>
  )
}
