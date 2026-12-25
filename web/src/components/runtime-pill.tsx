import { useState } from 'react'
import {
  CircleDotDashedIcon, GaugeIcon, GitBranchIcon, HardDriveIcon, LoaderCircleIcon, PauseIcon, PlayIcon,
  RefreshCwIcon, SettingsIcon, TriangleAlertIcon, WorkflowIcon, type LucideIcon,
} from 'lucide-react'
import { Link, useNavigate } from 'react-router'
import { ChevronDownIcon } from 'lucide-react'
import { Button, buttonVariants } from '@/components/ui/button'
import { Hint } from '@/components/hint'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Skeleton } from '@/components/ui/skeleton'
import { usePauseResume, useRuntime, useSyncNow } from '@/hooks/use-runtime'
import { useLiveStatus } from '@/lib/api/events'
import { formatRelative, useNow } from '@/lib/format-run'
import type { RuntimeStatus } from '@/lib/api/types'
import { repoPath, useRepoId, workflowBoardPath } from '@/lib/repo'
import { cn } from '@/lib/utils'

export type PillKind = 'running' | 'idle' | 'paused' | 'external' | 'setup' | 'stopped'

export interface PillModel {
  kind: PillKind
  label: string
  /** short label for narrow screens */
  short: string
  tone: string
  dot: string
}

/** "3 min", "90 s": the idle sync pace in words. */
export function formatEvery(seconds: number): string {
  return seconds < 120 ? `${Math.round(seconds)} s` : `${Math.round(seconds / 60)} min`
}

/** Pure mapping from runtime status to the pill's look (unit-tested). */
export function pillModel(s: RuntimeStatus): PillModel {
  const needsSetup = s.needs_setup.length > 0
  if (needsSetup) return { kind: 'setup', label: 'Setup needed', short: 'Setup', tone: 'text-status-fail-text bg-status-fail/10 ring-status-fail/25', dot: 'bg-status-fail' }
  if (s.state === 'external') return { kind: 'external', label: 'Runtime in another process', short: 'External', tone: 'text-status-active-text bg-status-active/10 ring-status-active/25', dot: 'bg-status-active' }
  if (s.state === 'paused') return { kind: 'paused', label: 'Paused', short: 'Paused', tone: 'text-status-warn-text bg-status-warn/12 ring-status-warn/30', dot: 'bg-status-warn' }
  if (s.state === 'stopped') return { kind: 'stopped', label: 'Stopped', short: 'Stopped', tone: 'text-muted-foreground bg-muted ring-border', dot: 'bg-muted-foreground/50' }
  const active = s.running
  if (s.idle && active === 0 && s.poll_every_s) {
    return {
      kind: 'idle', label: `Idle: syncing every ${formatEvery(s.poll_every_s)}`, short: 'Idle',
      tone: 'text-muted-foreground bg-muted ring-border', dot: 'bg-muted-foreground/60',
    }
  }
  if (active === 0) {
    const word = s.idle ? 'Idle' : 'Running'
    return { kind: 'idle', label: word, short: word, tone: 'text-muted-foreground bg-muted ring-border', dot: 'bg-muted-foreground/60' }
  }
  return {
    kind: 'running', label: `Running · ${active} active`, short: `${active} active`,
    tone: 'text-status-ok-text bg-status-ok/10 ring-status-ok/25', dot: 'bg-status-ok',
  }
}

const KIND_ICON: Partial<Record<PillKind, LucideIcon>> = {
  paused: PauseIcon, external: CircleDotDashedIcon, setup: TriangleAlertIcon,
}

function Row({ icon: Icon, label, children }: { icon: LucideIcon; label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-start gap-2.5 px-0.5 py-1">
      <Icon className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />
      <div className="min-w-0 flex-1">
        <div className="text-[11px] font-medium tracking-wide text-muted-foreground uppercase">{label}</div>
        <div className="text-sm break-words">{children}</div>
      </div>
    </div>
  )
}

/** Where a repo that needs setup is sent: the workflows page when only a workflow is missing, else the repo settings. */
export function setupPath(repo: string, status: RuntimeStatus): string {
  const onlyWorkflow = status.needs_setup.length > 0 && status.needs_setup.every((n) => n === 'no_active_workflow')
  return repoPath(repo, onlyWorkflow ? '/workflows' : '/settings')
}

const STATE_TITLE: Record<RuntimeStatus['state'], string> = {
  running: 'Running', paused: 'Paused', external: 'External engine', stopped: 'Stopped',
}

function stateDetail(s: RuntimeStatus): string {
  const queued = s.queued ? `, ${s.queued} queued` : ''
  if (s.state === 'paused') return `new runs wait until you resume${queued}`
  if (s.state === 'external') return 'another mifal process runs the workflows'
  if (s.state === 'stopped') return 'the engine is not running'
  if (s.idle && s.poll_every_s) return `idle, syncing every ${formatEvery(s.poll_every_s)}${queued}`
  return `${s.running} of ${s.max_concurrent} run slots busy${queued}`
}

function PillBody({ status, onNavigate }: { status: RuntimeStatus; onNavigate: () => void }) {
  const repo = useRepoId()
  const now = useNow(true, 15_000)
  const sync = useSyncNow()
  const pause = usePauseResume()
  const paused = status.state === 'paused'
  const external = status.state === 'external'
  return (
    <div className="flex flex-col gap-1" data-testid="runtime-popover">
      <p className="px-1 pb-1 text-sm" data-testid="runtime-summary">
        <span className="font-semibold">{status.state === 'running' && status.idle && status.running === 0 ? 'Idle' : STATE_TITLE[status.state]}</span>
        <span className="text-muted-foreground"> · {stateDetail(status)}</span>
      </p>
      <Row icon={WorkflowIcon} label="Active workflows">
        {status.active_workflows.length > 0 ? (
          <span className="flex flex-wrap gap-x-3 gap-y-1">
            {status.active_workflows.map((w) => (
              <Link key={w} to={workflowBoardPath(repo, w)} onClick={onNavigate} className="touch-target-inline inline-flex items-center gap-1 font-mono font-medium underline-offset-4 hover:underline">
                {w}
              </Link>
            ))}
          </span>
        ) : (
          <span className="text-muted-foreground">None active</span>
        )}
      </Row>
      <Row icon={GitBranchIcon} label="Repository">
        {status.repo ? <span className="font-mono">{status.repo}</span> : <span className="text-muted-foreground">Not detected</span>}
      </Row>
      <Row icon={RefreshCwIcon} label="Last sync">
        <span data-testid="runtime-last-sync">{status.last_sync_at ? formatRelative(status.last_sync_at, now) : 'Never'}</span>
        {status.sync_error && (
          <p role="alert" className="mt-1 rounded-md bg-status-fail/10 px-2 py-1 text-xs text-status-fail-text">{status.sync_error}</p>
        )}
      </Row>
      {status.github_calls_1h != null && (
        <Row icon={GaugeIcon} label="GitHub API">
          <span data-testid="runtime-github-api" className="flex flex-wrap gap-x-2.5 gap-y-0.5">
            <Hint text="GitHub API calls in the last hour">{status.github_calls_1h} calls/h</Hint>
            {status.github_calls_1h > 0 && (
              <Hint text="Share of calls answered 304 Not Modified (cheap: they do not count against the rate limit)">{status.github_not_modified_pct ?? 0}% not modified</Hint>
            )}
            {status.github_remaining != null && <Hint text="Rate limit left in the current window">{status.github_remaining} left</Hint>}
          </span>
        </Row>
      )}
      {status.disk_free_gb != null && (
        <Row icon={HardDriveIcon} label="Disk">
          <span data-testid="runtime-disk-free" className={cn(status.disk_min_gb != null && status.disk_free_gb < status.disk_min_gb && 'text-status-warn-text')}>
            {status.disk_free_gb} GB free
            {status.disk_min_gb != null && <span className="text-muted-foreground"> (runs need {status.disk_min_gb} GB)</span>}
          </span>
        </Row>
      )}
      {external && (
        <p className="rounded-md bg-muted px-2.5 py-2 text-xs text-muted-foreground">
          {status.external_owner ? `Owned by ${status.external_owner}. ` : ''}Runs and cancellations are handed to that process.
        </p>
      )}
      <div className="mt-1 grid grid-cols-2 gap-1.5">
        <Button variant="outline" className="max-md:h-11" data-testid="runtime-sync" disabled={sync.isPending} onClick={() => sync.mutate()}>
          {sync.isPending ? <LoaderCircleIcon className="animate-spin" /> : <RefreshCwIcon />} Sync now
        </Button>
        <Button
          variant="outline"
          className="max-md:h-11"
          data-testid="runtime-toggle"
          disabled={pause.isPending || external || status.state === 'stopped'}
          onClick={() => pause.mutate(!paused)}
        >
          {paused ? <PlayIcon /> : <PauseIcon />} {paused ? 'Resume' : 'Pause'}
        </Button>
      </div>
      <Link to={repoPath(repo, '/settings')} onClick={onNavigate} className={cn(buttonVariants({ variant: 'ghost' }), 'justify-start text-muted-foreground max-md:h-11')}>
        <SettingsIcon /> Runtime settings
      </Link>
    </div>
  )
}

/** Header pill showing runtime state; a popover has details and quick actions. */
export function RuntimePill({ className }: { className?: string }) {
  const repo = useRepoId()
  const { data, isPending, isError } = useRuntime()
  const connected = useLiveStatus((s) => s.connected)
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)

  if (isPending) return <Skeleton className={cn('h-8 w-28 rounded-full max-md:h-11 max-md:w-11', className)} aria-label="Loading runtime status" />
  if (isError || !data) {
    return (
      <span className={cn('inline-flex h-8 items-center gap-1.5 rounded-full px-2.5 text-xs text-muted-foreground ring-1 ring-border ring-inset', className)}>
        <span aria-hidden className="size-2 rounded-full bg-muted-foreground/40" /> Offline
      </span>
    )
  }
  const m = pillModel(data)
  const Icon = KIND_ICON[m.kind]
  const pulse = m.kind === 'running'
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger
        data-testid="runtime-pill"
        data-state-kind={m.kind}
        aria-label={`Runtime: ${m.label}`}
        title={m.label}
        onClick={
          m.kind === 'setup'
            ? (e) => {
                // Setup needs attention: go straight to the place that fixes it.
                e.preventDefault()
                navigate(setupPath(repo, data))
              }
            : undefined
        }
        render={
          <button
            type="button"
            className={cn(
              'inline-flex h-8 shrink-0 items-center gap-2 whitespace-nowrap rounded-full px-3 text-xs font-medium ring-1 ring-inset outline-none transition-[background-color,box-shadow] focus-visible:ring-3 focus-visible:ring-ring/50 max-md:h-11 max-md:min-w-11 max-md:justify-center max-md:px-3',
              m.tone,
              className,
            )}
          />
        }
      >
        {Icon ? (
          <Icon className="size-3.5" aria-hidden />
        ) : (
          <span aria-hidden className="relative inline-flex size-2">
            <span className={cn('size-2 rounded-full', m.dot)} />
            {pulse && connected && <span className={cn('absolute inset-0 rounded-full opacity-60 motion-safe:animate-ping', m.dot)} />}
          </span>
        )}
        {/* the long label only where there is room (xl+); the short one goes first, before anything else gives way */}
        <span className="max-xl:hidden">{m.label}</span>
        <span className="hidden max-xl:inline max-[420px]:sr-only">{m.short}</span>
      </PopoverTrigger>
      {m.kind !== 'setup' && (
        <PopoverContent align="end" className="w-80 max-w-[calc(100vw-1.5rem)] gap-1 p-3">
          <PillBody status={data} onNavigate={() => setOpen(false)} />
        </PopoverContent>
      )}
    </Popover>
  )
}

/**
 * The phone's runtime state, in the More sheet (the header hides the pill below md). A row with the state; a tap opens
 * the pill's details below it, inside the sheet. "Setup needed" is a link to the place that fixes it.
 */
export function RuntimeSheetRow({ onNavigate }: { onNavigate: () => void }) {
  const repo = useRepoId()
  const { data, isPending, isError } = useRuntime()
  const [open, setOpen] = useState(false)
  const row = 'flex min-h-11 w-full items-center gap-3 rounded-lg px-3 text-left text-sm font-medium outline-none transition-colors active:bg-muted focus-visible:bg-muted'
  if (isPending) return <Skeleton className="my-0.5 h-11 w-full rounded-lg" aria-label="Loading runtime status" data-testid="sheet-runtime" />
  if (isError || !data) {
    return (
      <div data-testid="sheet-runtime" className={cn(row, 'text-muted-foreground')}>
        <span aria-hidden className="size-2.5 rounded-full bg-muted-foreground/40" />
        <span className="min-w-0 flex-1 truncate">Runtime</span>
        <span className="text-xs">Offline</span>
      </div>
    )
  }
  const m = pillModel(data)
  const Icon = KIND_ICON[m.kind]
  const dot = Icon ? <Icon className="size-4 shrink-0" aria-hidden /> : <span aria-hidden className={cn('size-2.5 shrink-0 rounded-full', m.dot)} />
  if (m.kind === 'setup') {
    return (
      <Link to={setupPath(repo, data)} onClick={onNavigate} data-testid="sheet-runtime" data-state-kind={m.kind} className={cn(row, 'text-foreground/80')}>
        <span className="min-w-0 flex-1 truncate">Runtime</span>
        <span className="flex items-center gap-2 text-xs text-status-fail-text">{dot}{m.label}</span>
      </Link>
    )
  }
  return (
    <div>
      <button
        type="button"
        data-testid="sheet-runtime"
        data-state-kind={m.kind}
        aria-expanded={open}
        aria-controls="sheet-runtime-details"
        onClick={() => setOpen((o) => !o)}
        className={cn(row, 'text-foreground/80')}
      >
        <span className="min-w-0 flex-1 truncate">Runtime</span>
        <span className="flex items-center gap-2 text-xs text-muted-foreground">{dot}{m.short}</span>
        <ChevronDownIcon className={cn('size-4 text-muted-foreground transition-transform', open && 'rotate-180')} aria-hidden />
      </button>
      {open && (
        <div id="sheet-runtime-details" className="mx-1 mb-1 rounded-lg border bg-muted/30 p-3">
          <PillBody status={data} onNavigate={onNavigate} />
        </div>
      )}
    </div>
  )
}
