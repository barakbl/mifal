// The Options and Build steps once directions exist: one card per option of the active round with what its build is doing
// (progress and cost), its demo when built (side by side on a desktop, one tab at a time on a phone), why it failed and
// how to retry, and "Pick this" / "Refine".
import { useState } from 'react'
import { Link } from 'react-router'
import { CheckCircle2Icon, CircleAlertIcon, ExpandIcon, Loader2Icon, RotateCcwIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import type { PlannedOption, StudioJob, StudioState } from '@/lib/api/types'
import { elapsedMs, formatCost, formatDuration, useNow } from '@/lib/format-run'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { DemoFrame } from './DemoFrame'
import { useBuildOption } from './hooks'
import { BriefChangedNote, RebuildButtons, RebuildDialog } from './RebuildOptions'
import { buildProgress, buildTotals, failedJob, liveBuild, optionCardStatus, optionLabel, type OptionCardStatus } from './options'
import { focusSearch } from './pins'
import { latestVersion } from './versions'

const PHASE: Record<string, string> = {
  starting: 'Starting', working: 'Working', selfcheck: 'Checking its own work', screenshots: 'Taking screenshots', done: 'Done', failed: 'Failed',
}
const CHIP: Record<OptionCardStatus, { label: string; cls: string }> = {
  built: { label: 'Built', cls: 'bg-status-ok/12 text-status-ok-text' },
  building: { label: 'Building', cls: 'bg-brand/12 text-brand' },
  waiting: { label: 'Waiting', cls: 'bg-muted text-muted-foreground' },
  failed: { label: 'Build failed', cls: 'bg-status-fail/12 text-status-fail-text' },
  idle: { label: 'Not built', cls: 'bg-muted text-muted-foreground' },
}
const COLS: Record<number, string> = { 1: 'md:grid-cols-1', 2: 'md:grid-cols-2', 3: 'md:grid-cols-2 xl:grid-cols-3' }

function BuildProgress({ id, job }: { id: string; job: StudioJob }) {
  const now = useNow(job.status === 'running')
  const share = buildProgress(job)
  return (
    <div className="space-y-1.5" data-testid={`build-progress-${id}`}>
      <div role="progressbar" aria-label="Build progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(share * 100)} className="h-1.5 overflow-hidden rounded-full bg-muted">
        <div className="h-full rounded-full bg-brand transition-[width]" style={{ width: `${Math.round(share * 100)}%` }} />
      </div>
      <p className="flex flex-wrap items-center gap-x-3 text-xs text-muted-foreground tabular-nums">
        <span>{PHASE[job.phase ?? 'working'] ?? 'Working'}</span>
        <span>{formatDuration(elapsedMs(job.started_at, null, now))}</span>
        <span className="ml-auto">{formatCost(job.cost_usd)} of {formatCost(job.cap_usd)}</span>
      </p>
    </div>
  )
}

function Card({ number, state, option, status, picked, hasPick, parked, picking, onPick, onRefine, hidden }: {
  number: number; state: StudioState; option: PlannedOption; status: OptionCardStatus; picked: boolean; hasPick: boolean
  parked: boolean; picking: boolean; onPick: () => void; onRefine: () => void; hidden: boolean
}) {
  const repo = useRepoId()
  const build = useBuildOption(number, option.id)
  const versions = state.options.find((o) => o.id === option.id)?.versions ?? []
  const version = latestVersion(versions)
  const live = liveBuild(state.jobs, option.id) ?? state.jobs.filter((j) => j.option === option.id && j.kind === 'build').at(-1) ?? null
  const failed = failedJob(state.jobs, option.id)
  const lastCost = state.jobs.filter((j) => j.option === option.id && j.kind === 'build').at(-1)?.cost_usd ?? 0
  const chip = CHIP[status]
  return (
    <li
      data-testid={`option-card-${option.id}`} data-status={status} aria-label={optionLabel(option)}
      className={cn('min-w-0 space-y-2.5 rounded-xl border bg-card p-3', picked && 'border-brand ring-1 ring-brand/40', hidden && 'max-md:hidden')}
    >
      <div className="flex items-start gap-2">
        <h3 className="min-w-0 flex-1 text-sm font-medium">{optionLabel(option)}</h3>
        <span data-testid={`option-status-${option.id}`} className={cn('shrink-0 rounded-full px-2 py-0.5 text-xs font-medium', chip.cls)}>{chip.label}</span>
      </div>
      {option.direction && <p className="line-clamp-3 text-xs text-muted-foreground">{option.direction}</p>}

      {status === 'building' && live && <BuildProgress id={option.id} job={live} />}
      {status === 'waiting' && <p className="text-xs text-muted-foreground">Waiting for a build slot.</p>}
      {status === 'idle' && parked && state.paused && (
        <p data-testid="build-paused" className="text-xs text-status-fail-text">The run budget is used up, so nothing can be built. Raise it to go on.</p>
      )}
      {status === 'idle' && parked && !state.paused && (
        <Button size="sm" variant="outline" className="max-md:h-11" data-testid={`option-build-${option.id}`} disabled={build.isPending} onClick={() => build.mutate()}>
          Build {optionLabel(option)}
        </Button>
      )}
      {status === 'failed' && failed && (
        <div role="alert" className="space-y-2 rounded-lg border border-status-fail-text/30 p-2.5 text-xs text-status-fail-text">
          <p className="flex items-start gap-1.5"><CircleAlertIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden /><span className="font-medium">{version ? 'The last change failed' : 'No demo: the build stopped'}{failed.error ? `. ${failed.error}` : ''}</span></p>
          <p className="text-muted-foreground">This build cost {formatCost(failed.cost_usd)} before it stopped. The other options are not affected.</p>
          {parked && !state.paused && (
            <Button size="sm" variant="outline" className="max-md:h-11" data-testid={`option-retry-${option.id}`} disabled={build.isPending} onClick={() => build.mutate()}>
              <RotateCcwIcon /> Retry · ~{formatCost(failed.cap_usd)}
            </Button>
          )}
        </div>
      )}
      {status === 'built' && version && (
        <>
          <DemoFrame number={number} option={option.id} version={version} className="h-56 w-full" />
          <p className="flex flex-wrap items-center gap-x-3 text-xs text-muted-foreground tabular-nums">
            <span>Cost {formatCost(lastCost)}</span>
            <Link
              data-testid={`option-open-${option.id}`} className="ml-auto inline-flex items-center gap-1 underline underline-offset-2 max-md:min-h-11"
              to={repoPath(repo, `/design/${number}/view`) + focusSearch({ option: option.id, version })} target="_blank" rel="noopener"
            >
              <ExpandIcon className="size-3.5" aria-hidden /> Open full screen
            </Link>
          </p>
        </>
      )}

      {status === 'built' && (picked ? (
        <div className="space-y-2">
          <p className="flex items-center gap-1.5 text-xs font-medium text-brand" data-testid={`option-picked-${option.id}`}>
            <CheckCircle2Icon className="size-4" aria-hidden /> Picked: changes go to this option
          </p>
          <Button size="sm" className="w-full max-md:h-11" data-testid="option-refine" onClick={onRefine}>Refine</Button>
        </div>
      ) : (
        <div className="space-y-1.5">
          {hasPick && <p className="text-xs text-muted-foreground" data-testid={`option-notpicked-${option.id}`}>Not picked</p>}
          <Button size="sm" variant={hasPick ? 'outline' : 'default'} className="w-full max-md:h-11" data-testid={`option-pick-${option.id}`} disabled={picking || !parked} onClick={onPick}>
            Pick this
          </Button>
        </div>
      ))}
    </li>
  )
}

export function OptionCards({ number, state, options, picked, picking, onPick, onRefine, briefChanged = false }: {
  briefChanged?: boolean; number: number; state: StudioState; options: PlannedOption[]; picked: string | null; picking: boolean
  onPick: (id: string) => void; onRefine: () => void
}) {
  const parked = state.status === 'waiting'
  const statuses = options.map((o) => {
    const versions = state.options.find((x) => x.id === o.id)?.versions ?? []
    const others = state.jobs.some((j) => j.status === 'running' && j.kind === 'build' && j.option !== o.id)
    return optionCardStatus(state.jobs, o.id, versions, others)
  })
  const ids = options.map((o) => o.id)
  const [sel, setSel] = useState<string | null>(null)
  const [rebuilding, setRebuilding] = useState(false)
  const current = ids.includes(sel ?? '') ? (sel as string) : (picked && ids.includes(picked) ? picked : ids[0])
  const buildingNow = statuses.includes('building') || statuses.includes('waiting')
  const totals = buildTotals(state.jobs, ids)
  const run = state.budget_usd
  const canRebuild = parked && !state.jobs.some((j) => j.status === 'running' && j.option)
  return (
    <div className="space-y-3" data-testid="option-cards">
      <div className="flex flex-wrap items-center justify-end gap-1.5">
        <RebuildButtons briefChanged={briefChanged} canRebuild={canRebuild} onOpen={() => setRebuilding(true)} testId="cards-more-actions" />
      </div>
      <BriefChangedNote show={briefChanged && canRebuild} />
      <RebuildDialog number={number} state={state} open={rebuilding} onOpenChange={setRebuilding} onStarted={() => { setRebuilding(false); setSel(null) }} />
      {buildingNow && (
        <p role="status" data-testid="build-totals" className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-xl border bg-card p-3 text-xs text-muted-foreground tabular-nums">
          <Loader2Icon className="size-3.5 animate-spin text-brand" aria-hidden />
          <span className="font-medium text-foreground">Cost so far {formatCost(totals.cost)} of ~{formatCost(totals.cap)}</span>
          <span>Run budget {formatCost(state.spent_usd)} of {formatCost(run)}</span>
        </p>
      )}
      {options.length > 1 && (
        <div role="tablist" aria-label="Options" className="flex flex-wrap gap-1.5 md:hidden">
          {options.map((o, i) => (
            <Button
              key={o.id} role="tab" size="sm" aria-selected={o.id === current} variant={o.id === current ? 'secondary' : 'ghost'} className="max-md:h-11"
              data-testid={`tab-${o.id}`} onClick={() => setSel(o.id)}
            >
              {optionLabel(o)}<span className="sr-only"> ({CHIP[statuses[i]].label})</span>
            </Button>
          ))}
        </div>
      )}
      <ul data-testid="side-by-side" className={cn('grid gap-3', COLS[Math.min(3, Math.max(1, options.length))])}>
        {options.map((o, i) => (
          <Card
            key={o.id} number={number} state={state} option={o} status={statuses[i]} picked={picked === o.id} hasPick={picked !== null && ids.includes(picked)}
            parked={parked} picking={picking} onPick={() => onPick(o.id)} onRefine={onRefine} hidden={o.id !== current}
          />
        ))}
      </ul>
    </div>
  )
}
