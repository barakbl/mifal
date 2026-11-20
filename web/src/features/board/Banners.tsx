import { LoaderCircleIcon, PauseIcon, PlayIcon, TriangleAlertIcon } from 'lucide-react'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import { usePauseResume } from '@/hooks/use-runtime'
import type { RuntimeStatus, SetupNeed } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'

export const SETUP_COPY: Record<SetupNeed, string> = {
  no_active_workflow: 'No workflow is active yet.',
  no_active_factory: 'No workflow is active yet.',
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
      <span className={cn('shrink-0', tone === 'warn' ? 'text-status-warn' : 'text-status-fail')}>{icon}</span>
      <div className="min-w-0 flex-1 basis-56">{children}</div>
      {action}
    </div>
  )
}

/** Paused, sync error and setup banners above the board. `no_active_workflow` is handled by onboarding. */
export function BoardBanners({ runtime }: { runtime: RuntimeStatus }) {
  const repo = useRepoId()
  const pause = usePauseResume()
  const needs = runtime.needs_setup.filter((n) => n !== 'no_active_workflow' && n !== 'no_active_factory')
  const paused = runtime.state === 'paused'
  if (!paused && !runtime.sync_error && needs.length === 0) return null
  return (
    <div className="flex flex-col gap-2" data-testid="board-banners">
      {paused && (
        <Banner
          tone="warn"
          icon={<PauseIcon className="size-4" />}
          action={
            <Button size="sm" variant="outline" className="max-md:h-9" disabled={pause.isPending} onClick={() => pause.mutate(false)} data-testid="banner-resume">
              {pause.isPending ? <LoaderCircleIcon className="animate-spin" /> : <PlayIcon />} Resume
            </Button>
          }
        >
          <strong className="font-medium">Runtime paused:</strong> new issues won’t start. Running steps finish first.
        </Banner>
      )}
      {runtime.sync_error && (
        <Banner
          tone="fail"
          icon={<TriangleAlertIcon className="size-4" />}
          action={<Link to={repoPath(repo, '/settings')} className="text-sm font-medium underline underline-offset-4">Open settings</Link>}
        >
          <strong className="font-medium">{/^The active (factory|workflow)/.test(runtime.sync_error) ? 'Workflow problem.' : 'GitHub sync failed.'}</strong>{' '}
          <span className="break-words text-muted-foreground">{runtime.sync_error}</span>
        </Banner>
      )}
      {needs.length > 0 && (
        <Banner
          tone="fail"
          icon={<TriangleAlertIcon className="size-4" />}
          action={<Link to={repoPath(repo, '/settings')} className="text-sm font-medium underline underline-offset-4">Fix in settings</Link>}
        >
          <strong className="font-medium">Setup needed.</strong> <span className="text-muted-foreground">{needs.map((n) => SETUP_COPY[n]).join(' ')}</span>
        </Banner>
      )}
    </div>
  )
}
