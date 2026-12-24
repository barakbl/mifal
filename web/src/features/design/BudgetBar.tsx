// The run budget of the studio: a sticky chip on a phone, a card on desktop, a warning near the cap and "Raise budget" when paused.
import { useState } from 'react'
import { CircleAlertIcon, Loader2Icon, TriangleAlertIcon, WalletIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import type { StudioState } from '@/lib/api/types'
import { elapsedMs, formatCost, formatDuration, useNow } from '@/lib/format-run'
import { cn } from '@/lib/utils'
import { useRaiseBudget } from './hooks'

/** What the budget meter shows: share used (0..1), and the tone it is drawn in. */
export function budgetMeter(s: Pick<StudioState, 'budget_usd' | 'spent_usd' | 'paused'>): { share: number; tone: 'ok' | 'warn' | 'fail' } {
  const share = s.budget_usd > 0 ? Math.min(1, s.spent_usd / s.budget_usd) : 1
  return { share, tone: s.paused ? 'fail' : share >= 0.8 ? 'warn' : 'ok' }
}

const TONE: Record<'ok' | 'warn' | 'fail', string> = {
  ok: 'bg-status-ok', warn: 'bg-status-warn', fail: 'bg-status-fail',
}

export function RaiseBudgetDialog({ open, onOpenChange, number, current }: {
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


const PHASE: Record<string, string> = {
  starting: 'Starting', working: 'Working', selfcheck: 'Checking its own work', screenshots: 'Taking screenshots', done: 'Done', failed: 'Failed',
}

/** The running job: its phase, live steps (turns) and elapsed time. */
function LiveJob({ job }: { job: StudioState['jobs'][number] }) {
  const now = useNow(true)
  const elapsed = elapsedMs(job.started_at, null, now)
  return (
    <p data-testid="budget-live" className="mt-2.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground tabular-nums">
      <Loader2Icon className="size-3.5 animate-spin text-brand" aria-hidden />
      <span>{PHASE[job.phase ?? 'working'] ?? 'Working'}</span>
      {job.num_turns != null && <span>{job.num_turns} {job.num_turns === 1 ? 'step' : 'steps'}</span>}
      {elapsed != null && <span>{formatDuration(elapsed)} elapsed</span>}
      <span>{formatCost(job.cost_usd)} of {formatCost(job.cap_usd)} for this job</span>
    </p>
  )
}

export function BudgetBar({ s, parked, onRaise }: { s: StudioState; parked: boolean; onRaise: () => void }) {
  const meter = budgetMeter(s)
  const running = s.jobs.some((j) => j.status === 'running')
  const near = meter.tone === 'warn'
  return (
    <>
      <div
        data-testid="budget-chip" role="status" aria-label="Run budget"
        className="sticky top-[calc(3.5rem+var(--safe-top))] z-20 -mx-4 flex items-center gap-2 border-b bg-background/90 px-4 py-1.5 text-xs backdrop-blur md:hidden"
      >
        <WalletIcon className="size-3.5 text-muted-foreground" aria-hidden />
        <span className="tabular-nums">{formatCost(s.spent_usd)} of {formatCost(s.budget_usd)}</span>
        <span className={cn('size-2 rounded-full', TONE[meter.tone])} aria-hidden />
        {s.paused && <span className="font-medium text-status-fail-text">Paused</span>}
        {near && <span className="font-medium text-status-warn-text">Nearly at the cap</span>}
        {running && (
          <span className="ml-auto inline-flex items-center gap-1 text-muted-foreground"><Loader2Icon className="size-3 animate-spin text-brand" aria-hidden /> Working</span>
        )}
      </div>

      <section
        aria-label="Run budget" data-testid="design-budget" data-tone={meter.tone}
        className={cn('rounded-xl border bg-card p-3.5 sm:p-4', running && 'md:sticky md:top-[calc(3.5rem+var(--safe-top))] md:z-20')}
      >
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <WalletIcon className="size-4 text-muted-foreground" aria-hidden />
          <p className="text-sm font-medium tabular-nums" data-testid="budget-text">
            {formatCost(s.spent_usd)} of {formatCost(s.budget_usd)}
          </p>
          <span className="text-xs text-muted-foreground tabular-nums">{s.jobs.length} {s.jobs.length === 1 ? 'job' : 'jobs'}</span>
          {parked && (
            <Button variant="outline" size="sm" className="ml-auto max-md:hidden" data-testid="raise-budget" onClick={onRaise}>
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
        {running && <LiveJob job={s.jobs.find((j) => j.status === 'running')!} />}
        {near && (
          <p data-testid="design-near-cap" className="mt-2.5 flex items-start gap-2 text-sm text-status-warn-text">
            <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden />
            Nearly at the cap: {formatCost(s.remaining_usd)} left. Raise the budget before the studio pauses.
          </p>
        )}
        {s.paused && parked && (
          <p role="alert" data-testid="design-paused" className="mt-2.5 flex items-start gap-2 text-sm text-status-fail-text">
            <CircleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden />
            The run budget is used up, so the studio is paused. Raise it to go on.
          </p>
        )}
        {s.paused && parked && (
          <Button className="mt-2.5 w-full md:hidden max-md:h-11" data-testid="raise-budget-inline" onClick={onRaise}>
            <WalletIcon /> Raise budget
          </Button>
        )}
      </section>
    </>
  )
}
