import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CompassIcon, LoaderCircleIcon, PauseIcon, PlayIcon, TriangleAlertIcon, XIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { usePauseResume } from '@/hooks/use-runtime'
import { api, qk } from '@/lib/api/client'
import type { BaseHealth, DiskBanner as DiskBannerInfo, FlakeBudget, RuntimeStatus, SetupNeed } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { useOverrideBaseHealth, useRerunBaseHealth } from './merge'

export const SETUP_COPY: Record<SetupNeed, string> = {
  no_active_workflow: 'No workflow is active yet.',
  no_repo: 'No GitHub repository detected: the board needs a GitHub remote.',
  gh_missing: 'The GitHub CLI (gh) is not installed.',
  gh_auth: 'The GitHub CLI is not signed in.',
  git_missing: 'Git is not installed.',
}

function Banner({ tone, icon, children, action }: { tone: 'warn' | 'fail'; icon: React.ReactNode; children: React.ReactNode; action?: React.ReactNode }) {
  return (
    <div
      role={tone === 'fail' ? 'alert' : 'status'}
      className={cn(
        'flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg px-3 py-2 text-sm ring-1 ring-inset',
        tone === 'warn' ? 'bg-status-warn/10 text-foreground ring-status-warn/30' : 'bg-status-fail/8 text-foreground ring-status-fail/25',
      )}
    >
      <span className={cn('shrink-0', tone === 'warn' ? 'text-status-warn-text' : 'text-status-fail-text')}>{icon}</span>
      <div className="min-w-0 flex-1 basis-56">{children}</div>
      {action}
    </div>
  )
}

const verifyDismissKey = (repo: string) => `mifal:verify-banner-dismissed:${repo}`
function readDismissed(repo: string): boolean {
  try { return window.localStorage.getItem(verifyDismissKey(repo)) === '1' } catch { return false }
}
function writeDismissed(repo: string) {
  try { window.localStorage.setItem(verifyDismissKey(repo), '1') } catch { /* storage blocked: it shows again next time */ }
}

/** "mifal hasn't verified how to run this repo yet": only with an active workflow and no profile; dismissible per repo. */
export function VerifyBanner({ runtime }: { runtime: RuntimeStatus }) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const [dismissed, setDismissed] = useState(() => readDismissed(repo))
  // the board's runtime status says whether a profile exists, so the banner renders with the board (no layout shift
  // under a pointer that is about to drag a card); the profile query only adds "verifying" and the run link
  const known = runtime.has_profile
  const enabled = runtime.active_workflows.length > 0 && !dismissed && known !== true
  const profile = useQuery({ queryKey: qk.profile(repo), queryFn: () => api.getProfile(repo), enabled, staleTime: 30_000 })
  const verify = useMutation({
    mutationFn: () => api.explore(repo, { mode: 'verify' }),
    onSuccess: () => toast.success('Verifying how this repo runs', { description: 'Install and checks run on a clean copy of the base branch.' }),
    onError: (e: Error) => toast.error('Could not start verification', { description: e.message }),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: qk.profile(repo) })
      void qc.invalidateQueries({ queryKey: qk.runsAll(repo) })
      void qc.invalidateQueries({ queryKey: qk.repos })
    },
  })
  if (!enabled) return null
  if (known == null && (!profile.data || profile.data.profile !== null)) return null // an older server: wait for the query
  if (profile.data && profile.data.profile !== null) return null
  const ref = profile.data?.explore_run ?? null
  const verifying = profile.data?.verifying ?? false
  return (
    <div data-testid="verify-banner" className="flex flex-col gap-2">
      <Banner
        tone="warn"
        icon={verifying ? <LoaderCircleIcon className="size-4 animate-spin motion-reduce:animate-none" /> : <CompassIcon className="size-4" />}
        action={
          <div className="flex items-center gap-1">
            {verifying ? (
              ref && <Link to={repoPath(repo, `/runs/${encodeURIComponent(ref.ticket || 'explore')}/${ref.seq}`)} className="text-sm font-medium underline underline-offset-4 touch-target-inline">View run</Link>
            ) : (
              <Button size="sm" variant="outline" disabled={verify.isPending} onClick={() => verify.mutate()} data-testid="banner-verify">
                {verify.isPending ? <LoaderCircleIcon className="animate-spin" /> : <CompassIcon />} Verify
              </Button>
            )}
            <Button
              size="icon-sm"
              variant="ghost"
              className="text-muted-foreground max-md:size-9"
              aria-label="Dismiss"
              data-testid="banner-verify-dismiss"
              onClick={() => { writeDismissed(repo); setDismissed(true) }}
            >
              <XIcon />
            </Button>
          </div>
        }
      >
        {verifying ? (
          <><strong className="font-medium">Verifying how this repo runs…</strong> <span className="text-muted-foreground">The explorer is running install and checks.</span></>
        ) : (
          <><strong className="font-medium">mifal hasn’t verified how to run this repo yet.</strong> <span className="text-muted-foreground">Verify it so agents use install and check commands that really work.</span></>
        )}
      </Banner>
    </div>
  )
}

/** "N tests quarantined for over 7 days": a quarantined test is not run by the required check, so it must not stay. */
export function QuarantineBanner({ overdue }: { overdue: number }) {
  const repo = useRepoId()
  if (overdue <= 0) return null
  return (
    <div data-testid="quarantine-banner" className="flex flex-col gap-2">
      <Banner
        tone="warn"
        icon={<TriangleAlertIcon className="size-4" />}
        action={<Link to={repoPath(repo, '/logs')} className="text-sm font-medium underline underline-offset-4 touch-target-inline">Flaky tests</Link>}
      >
        <strong className="font-medium">{overdue} {overdue === 1 ? 'test' : 'tests'} quarantined for over 7 days.</strong>{' '}
        <span className="text-muted-foreground">Its fix {overdue === 1 ? 'ticket is' : 'tickets are'} at the top of Ready.</span>
      </Banner>
    </div>
  )
}

/** "Flaky tests: 3% of main pushes in 7 days needed a retry · 6 active": the flake budget (2% of pushes, 5 tests) is spent. */
export function FlakeBudgetBanner({ budget }: { budget: FlakeBudget | null | undefined }) {
  const repo = useRepoId()
  if (!budget || !budget.banner) return null
  const percent = Math.round(budget.share * 1000) / 10
  return (
    <div data-testid="flake-budget-banner" className="flex flex-col gap-2">
      <Banner
        tone="warn"
        icon={<TriangleAlertIcon className="size-4" />}
        action={<Link to={repoPath(repo, '/logs')} className="text-sm font-medium underline underline-offset-4 touch-target-inline">Flaky tests</Link>}
      >
        <strong className="font-medium">Flaky tests: {percent}% of main pushes in 7 days needed a retry.</strong>{' '}
        <span className="text-muted-foreground">{budget.active} active {budget.active === 1 ? 'test' : 'tests'}; the budget is 2% and 5 tests.</span>
      </Banner>
    </div>
  )
}

/** "Merging is paused: `test` failed on main (abc1234)": the base branch is red, so the merge manager merges nothing. The
 * text is always visible (no hover); "Merge anyway" lifts the pause for this commit only, after a confirmation. */
export function BaseRedBanner({ health, workflow }: { health: BaseHealth | null | undefined; workflow: string }) {
  const [confirm, setConfirm] = useState(false)
  const override = useOverrideBaseHealth(workflow)
  const rerun = useRerunBaseHealth(workflow)
  if (!health) return null
  if (!health.paused && health.note) {
    return (
      <div data-testid="base-red-note">
        <Banner tone="warn" icon={<TriangleAlertIcon className="size-4" />}>
          <strong className="font-medium break-words">{health.note}</strong>
        </Banner>
      </div>
    )
  }
  if (!health.paused) return null
  const what = health.checks_failed.length ? health.checks_failed.map((n) => `\`${n}\``).join(', ') : 'CI'
  const branch = health.branch || 'main'
  return (
    <div data-testid="base-red-banner" className="flex flex-col gap-2">
      <Banner
        tone="warn"
        icon={<TriangleAlertIcon className="size-4" />}
        action={
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
            {health.run_url && (
              <a href={health.run_url} target="_blank" rel="noopener noreferrer" className="text-sm font-medium underline underline-offset-4 touch-target-inline" data-testid="base-red-run">
                View run on GitHub
              </a>
            )}
            {health.settled && (
              <Button size="sm" variant="outline" disabled={rerun.isPending} onClick={() => rerun.mutate()} data-testid="base-red-rerun">
                Re-run failed jobs
              </Button>
            )}
            <Button size="sm" variant="outline" disabled={override.isPending} onClick={() => setConfirm(true)} data-testid="base-red-override">
              Merge anyway
            </Button>
          </div>
        }
      >
        <strong className="font-medium break-words">Merging is paused: {what} failed on {branch} ({health.short_sha})</strong>{' '}
        <span className="text-muted-foreground">Waiting tasks resume when {branch} is green again.</span>
      </Banner>
      <AlertDialog open={confirm} onOpenChange={setConfirm}>
        <AlertDialogContent data-testid="base-red-confirm">
          <AlertDialogHeader>
            <AlertDialogTitle>Merge while {branch} is red?</AlertDialogTitle>
            <AlertDialogDescription>
              {branch} ({health.short_sha}) fails CI. Pull requests will merge onto it anyway, until a newer commit of {branch} fails.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction variant="destructive" data-testid="base-red-confirm-go" onClick={() => override.mutate(health.sha)}>
              Merge anyway
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}

/** "Waiting for disk space: 4.2 GB free, needs 10 GB": nothing starts until space is back (#359). */
export function DiskBanner({ disk }: { disk: DiskBannerInfo | null | undefined }) {
  if (!disk) return null
  return (
    <div data-testid="disk-banner">
      <Banner tone="warn" icon={<TriangleAlertIcon className="size-4" />}>
        <strong className="font-medium break-words">{disk.reason}</strong>{' '}
        <span className="text-muted-foreground">Runs, checks and merges start again when space is free.</span>
      </Banner>
    </div>
  )
}

/** Paused, sync error, setup, verify and quarantine banners above the board. `no_active_workflow` is handled by onboarding. */
export function BoardBanners({ runtime, quarantineOverdue = 0, baseHealth, disk, flakeBudget, workflow = 'default' }: {
  runtime: RuntimeStatus; quarantineOverdue?: number; baseHealth?: BaseHealth | null; disk?: DiskBannerInfo | null
  flakeBudget?: FlakeBudget | null; workflow?: string
}) {
  return (
    <>
      <RuntimeBanners runtime={runtime} />
      <VerifyBanner runtime={runtime} />
      <DiskBanner disk={disk} />
      <BaseRedBanner health={baseHealth} workflow={workflow} />
      <QuarantineBanner overdue={quarantineOverdue} />
      <FlakeBudgetBanner budget={flakeBudget} />
    </>
  )
}

/** "Claude usage limit reached; mifal resumes at 19:21 (3 runs waiting)": no agent step starts until then (#398). */
export function UsageLimitBanner({ runtime }: { runtime: Pick<RuntimeStatus, 'usage_limit_until' | 'usage_limit_waiting'> | undefined }) {
  const until = runtime?.usage_limit_until
  if (!until) return null
  const at = new Date(until)
  const time = Number.isNaN(at.getTime()) ? until : at.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false })
  const n = runtime?.usage_limit_waiting ?? 0
  return (
    <div data-testid="usage-limit-banner">
      <Banner tone="warn" icon={<PauseIcon className="size-4" />}>
        <strong className="font-medium break-words">Claude usage limit reached; mifal resumes at {time} ({n} {n === 1 ? 'run' : 'runs'} waiting)</strong>{' '}
        <span className="text-muted-foreground">Checks still run; agents start again by themselves.</span>
      </Banner>
    </div>
  )
}

function RuntimeBanners({ runtime }: { runtime: RuntimeStatus }) {
  const repo = useRepoId()
  const pause = usePauseResume()
  const needs = runtime.needs_setup.filter((n) => n !== 'no_active_workflow')
  const paused = runtime.state === 'paused'
  // the server pauses syncing until GitHub's quota refills (runtime/engine.py sync_now): a wait, not a failure
  const rateLimited = !!runtime.sync_error && /^GitHub's API rate limit/.test(runtime.sync_error)
  if (!paused && !runtime.sync_error && needs.length === 0 && !runtime.usage_limit_until) return null
  return (
    <div className="flex flex-col gap-2" data-testid="board-banners">
      <UsageLimitBanner runtime={runtime} />
      {paused && (
        <Banner
          tone="warn"
          icon={<PauseIcon className="size-4" />}
          action={
            <Button size="sm" variant="outline" disabled={pause.isPending} onClick={() => pause.mutate(false)} data-testid="banner-resume">
              {pause.isPending ? <LoaderCircleIcon className="animate-spin" /> : <PlayIcon />} Resume
            </Button>
          }
        >
          <strong className="font-medium">Runtime paused:</strong> new issues won’t start. Running steps finish first.
        </Banner>
      )}
      {runtime.sync_error && (
        <Banner
          tone={rateLimited ? 'warn' : 'fail'}
          icon={rateLimited ? <PauseIcon className="size-4" /> : <TriangleAlertIcon className="size-4" />}
          action={rateLimited ? undefined : <Link to={repoPath(repo, '/settings')} className="text-sm font-medium underline underline-offset-4 touch-target-inline">Open settings</Link>}
        >
          <strong className="font-medium">{rateLimited ? 'GitHub sync paused.' : /^The active (factory|workflow)/.test(runtime.sync_error) ? 'Workflow problem.' : 'GitHub sync failed.'}</strong>{' '}
          <span className="break-words text-muted-foreground">{runtime.sync_error}</span>
        </Banner>
      )}
      {needs.length > 0 && (
        <Banner
          tone="fail"
          icon={<TriangleAlertIcon className="size-4" />}
          action={<Link to={repoPath(repo, '/settings')} className="text-sm font-medium underline underline-offset-4 touch-target-inline">Fix in settings</Link>}
        >
          <strong className="font-medium">Setup needed.</strong> <span className="text-muted-foreground">{needs.map((n) => SETUP_COPY[n]).join(' ')}</span>
        </Banner>
      )}
    </div>
  )
}
