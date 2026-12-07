// The design studio at /r/:repo/design/:issue: the stage, the run budget, a canvas for demos and "Close design".
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { CircleAlertIcon, PaletteIcon, WalletIcon, XIcon } from 'lucide-react'
import NotFound from '@/app/NotFound'
import { SiteHeader } from '@/components/site-header'
import {
  Breadcrumb, BreadcrumbItem, BreadcrumbLink, BreadcrumbList, BreadcrumbPage, BreadcrumbSeparator,
} from '@/components/ui/breadcrumb'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { usePageTitle } from '@/hooks/use-page-title'
import { HttpError } from '@/lib/api/client'
import type { StudioState } from '@/lib/api/types'
import { formatCost } from '@/lib/format-run'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { BriefPanel } from './BriefPanel'
import { DemoFrame } from './DemoFrame'
import { useCloseDesign, useDesign, useRaiseBudget } from './hooks'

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

function Canvas({ number, state }: { number: number; state: StudioState }) {
  const [picked, setPicked] = useState<string | null>(null)
  const option = state.options.find((o) => o.id === picked) ?? state.options[0]
  if (!option || option.versions.length === 0) {
    return (
      <div
        data-testid="design-canvas-empty"
        className="grid min-h-[22rem] place-items-center rounded-xl border border-dashed bg-muted/30 p-6 text-center"
      >
        <div className="max-w-sm space-y-1.5">
          <PaletteIcon className="mx-auto size-6 text-muted-foreground" aria-hidden />
          <p className="text-sm font-medium">No demos yet</p>
          <p className="text-sm text-muted-foreground">Design options appear here as the studio makes them.</p>
        </div>
      </div>
    )
  }
  const version = option.versions[option.versions.length - 1]
  return (
    <div className="space-y-2" data-testid="design-canvas">
      <div className="flex flex-wrap items-center gap-1.5" role="tablist" aria-label="Options">
        {state.options.map((o) => (
          <Button
            key={o.id} role="tab" aria-selected={o.id === option.id} size="sm" className="max-md:h-11"
            variant={o.id === option.id ? 'secondary' : 'ghost'} onClick={() => setPicked(o.id)}
          >
            Option {o.id}
          </Button>
        ))}
        <span className="ml-auto text-xs text-muted-foreground tabular-nums">{version}</span>
      </div>
      <div className="overflow-hidden rounded-xl border">
        <DemoFrame number={number} option={option.id} version={version} className="h-[60dvh]" />
      </div>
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
  usePageTitle(valid ? [`#${number} design`, design.data?.stage ?? null] : ['Not found'])
  if (!valid) return <NotFound />
  if (design.error instanceof HttpError && design.error.status === 404) return <NotFound />
  const s = design.data
  const meter = s ? budgetMeter(s) : null
  const parked = s?.status === 'waiting'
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
            <Button variant="outline" className="max-md:h-11 max-md:w-full" data-testid="close-design" onClick={() => setClosing(true)}>
              <XIcon /> Close design
            </Button>
          )}
        </div>

        {s && meter && (
          <section aria-label="Run budget" data-testid="design-budget" className="rounded-xl border bg-card p-3.5 sm:p-4">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              <WalletIcon className="size-4 text-muted-foreground" aria-hidden />
              <p className="text-sm font-medium tabular-nums" data-testid="budget-text">
                {formatCost(s.spent_usd)} of {formatCost(s.budget_usd)}
              </p>
              <span className="text-xs text-muted-foreground tabular-nums">{s.jobs.length} {s.jobs.length === 1 ? 'job' : 'jobs'}</span>
              {parked && (
                <Button variant="outline" size="sm" className="ml-auto max-md:h-11" data-testid="raise-budget" onClick={() => setRaising(true)}>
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
          </section>
        )}

        {!s && design.isError ? (
          <div role="alert" data-testid="design-error" className="flex flex-wrap items-center gap-3 rounded-xl border border-status-fail-text/30 p-4 text-sm text-status-fail-text">
            <CircleAlertIcon className="size-4 shrink-0" aria-hidden />
            <span className="min-w-0 flex-1">{design.error instanceof Error ? design.error.message : 'Could not load the design studio.'}</span>
            <Button variant="outline" size="sm" className="max-md:h-11" onClick={() => void design.refetch()}>Retry</Button>
          </div>
        ) : s ? (
          <>
            <BriefPanel number={number} parked={parked} hasDemos={s.options.length > 0} />
            <Canvas number={number} state={s} />
          </>
        ) : <div className="min-h-[22rem] animate-pulse rounded-xl bg-muted/40" aria-busy="true" />}
      </main>
      {s && <RaiseBudgetDialog open={raising} onOpenChange={setRaising} number={number} current={s.budget_usd} />}
      <CloseDesignDialog open={closing} onOpenChange={setClosing} number={number} onClosed={() => navigate(repoPath(repo))} />
    </div>
  )
}
