import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ArrowRightIcon, CheckCircle2Icon, CircleAlertIcon, LayoutTemplateIcon, LoaderCircleIcon, SparklesIcon,
} from 'lucide-react'
import { Link, useNavigate } from 'react-router'
import { toast } from 'sonner'
import { FactoryGlyph } from '@/components/factory-glyph'
import { Badge } from '@/components/ui/badge'
import { Button, buttonVariants } from '@/components/ui/button'
import { api, HttpError, qk } from '@/lib/api/client'
import type { ActivationError, RunSummary, RuntimeStatus } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { useBoardCtxOptional } from './context'

function isActivationError(b: unknown): b is ActivationError {
  return typeof b === 'object' && b !== null && Array.isArray((b as ActivationError).issues)
}

function OptionCard({
  icon, title, badge, children, footer, testId,
}: { icon: React.ReactNode; title: string; badge?: string; children: React.ReactNode; footer: React.ReactNode; testId: string }) {
  return (
    <section
      data-testid={testId}
      className={cn(
        'flex flex-col gap-4 rounded-2xl border bg-card p-5 shadow-[var(--shadow-card)] sm:p-6',
        badge && 'border-brand/40 ring-1 ring-brand/15',
      )}
    >
      <div className="flex items-start gap-3">
        <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-muted text-foreground">{icon}</span>
        <div className="min-w-0 flex-1">
          <h2 className="flex flex-wrap items-center gap-2 text-base font-semibold tracking-tight">
            {title}
            {badge && <Badge className="bg-brand/10 text-brand ring-1 ring-brand/25 ring-inset">{badge}</Badge>}
          </h2>
        </div>
      </div>
      <div className="flex-1 text-sm leading-relaxed text-muted-foreground">{children}</div>
      <div className="flex flex-col gap-2">{footer}</div>
    </section>
  )
}

/** Inline progress for the explorer run: watches `runs?ticket=explore` (kept live by SSE `run` events). */
function ExploreProgress({ run, onOpen, onRetry, retrying }: { run: RunSummary; onOpen: () => void; onRetry: () => void; retrying: boolean }) {
  const navigate = useNavigate()
  const repo = useRepoId()
  const done = run.status === 'succeeded'
  const detail = useQuery({
    queryKey: qk.run(repo, 'explore', run.seq),
    queryFn: () => api.getRun(repo, 'explore', run.seq),
    enabled: done,
  })
  const factoryName = detail.data?.record.explore?.factory_name
  if (run.status === 'failed' || run.status === 'cancelled' || run.status === 'interrupted') {
    return (
      <div role="alert" className="flex flex-col gap-2 rounded-lg bg-status-fail/8 p-3 text-sm ring-1 ring-status-fail/25 ring-inset" data-testid="explore-failed">
        <p className="flex items-center gap-2 font-medium text-status-fail"><CircleAlertIcon className="size-4" /> Exploration {run.status === 'cancelled' ? 'was cancelled' : 'failed'}</p>
        {run.error && <p className="text-muted-foreground">{run.error.message}</p>}
        <div className="flex gap-2">
          <Button size="sm" variant="outline" onClick={onRetry} disabled={retrying}>Try again</Button>
          <Button size="sm" variant="ghost" onClick={onOpen}>View run</Button>
        </div>
      </div>
    )
  }
  if (done) {
    return (
      <div className="flex flex-col gap-2 rounded-lg bg-status-ok/10 p-3 text-sm ring-1 ring-status-ok/25 ring-inset" data-testid="explore-done">
        <p className="flex items-center gap-2 font-medium text-status-ok"><CheckCircle2Icon className="size-4" /> Draft factory ready</p>
        <p className="text-muted-foreground">The explorer wrote checks and agents for this repo. Nothing is active until you review and activate it.</p>
        <div className="flex gap-2">
          <Button size="sm" disabled={!factoryName} data-testid="review-draft" onClick={() => factoryName && navigate(repoPath(repo, `/f/${encodeURIComponent(factoryName)}`))}>
            Review draft factory <ArrowRightIcon />
          </Button>
          <Button size="sm" variant="ghost" onClick={onOpen}>View run</Button>
        </div>
      </div>
    )
  }
  return (
    <div className="flex flex-col gap-2 rounded-lg bg-status-active/8 p-3 text-sm ring-1 ring-status-active/25 ring-inset" data-testid="explore-running" role="status">
      <p className="flex items-center gap-2 font-medium text-status-active">
        <LoaderCircleIcon className="size-4 motion-safe:animate-spin" />
        {run.status === 'queued' ? 'Waiting to start…' : run.current.length ? `Exploring · ${run.current.join(', ')}` : 'Exploring the repository…'}
      </p>
      <p className="text-muted-foreground">This usually takes a few minutes. You can leave this page: it keeps going.</p>
      <div><Button size="sm" variant="ghost" onClick={onOpen}>Watch progress</Button></div>
    </div>
  )
}

/** First-run screen when no factory is active. */
export function Onboarding({ runtime }: { runtime: RuntimeStatus }) {
  const qc = useQueryClient()
  const repo = useRepoId()
  const ctx = useBoardCtxOptional()
  const [activationError, setActivationError] = useState<ActivationError | null>(null)
  const needsRepo = runtime.needs_setup.includes('no_repo')

  const explore = useMutation({
    mutationFn: () => api.explore(repo),
    onSuccess: (run) => {
      qc.setQueryData<RunSummary[]>(qk.runs(repo, 'explore'), (old = []) => [run, ...old.filter((r) => r.seq !== run.seq)])
      void qc.invalidateQueries({ queryKey: qk.runs(repo, 'explore') })
    },
    onError: (e: Error) => toast.error('Could not start the explorer', { description: e.message }),
  })
  const runs = useQuery({ queryKey: qk.runs(repo, 'explore'), queryFn: () => api.listRuns(repo, 'explore') })
  const latest = runs.data?.[0]
  const showProgress = !!latest

  const useDefault = useMutation({
    mutationFn: () => api.setActiveFactory(repo, 'default'),
    onSuccess: (status) => {
      setActivationError(null)
      qc.setQueryData(qk.runtime(repo), status)
      void qc.invalidateQueries({ queryKey: qk.board(repo) })
      toast.success('Default factory is active')
    },
    onError: (e: Error) => {
      if (e instanceof HttpError && e.status === 422 && isActivationError(e.body)) setActivationError(e.body)
      else toast.error('Could not activate the default factory', { description: e.message })
    },
  })

  return (
    <div className="mx-auto flex w-full max-w-4xl flex-col gap-6 py-6 sm:py-10" data-testid="onboarding">
      <div className="flex flex-col items-center text-center">
        <FactoryGlyph className="mb-5 max-w-full" />
        <h2 className="text-2xl font-semibold tracking-tight text-balance">Set up your factory</h2>
        <p className="mt-2 max-w-lg text-sm text-balance text-muted-foreground">
          A factory decides how each GitHub issue is planned, built, checked and reviewed. Pick a starting point; you can change everything in the editor later.
        </p>
      </div>

      {needsRepo && (
        <p className="rounded-lg bg-muted/60 px-4 py-3 text-sm text-muted-foreground ring-1 ring-border ring-inset" data-testid="onboarding-no-repo">
          The board needs a GitHub remote to read issues from. Add an <code className="font-mono text-xs">origin</code> remote (or set the repository by hand) in{' '}
          <Link to={repoPath(repo, '/settings')} className="font-medium text-foreground underline underline-offset-4">Settings</Link>, and the board will fill in.
        </p>
      )}

      <div className="grid gap-4 md:grid-cols-2">
        <OptionCard
          testId="onboarding-explore"
          icon={<SparklesIcon className="size-5 text-brand" />}
          title="Explore this repo"
          badge="Recommended"
          footer={
            showProgress && latest ? (
              <ExploreProgress
                run={latest}
                retrying={explore.isPending}
                onRetry={() => explore.mutate()}
                onOpen={() => ctx?.openRun(latest.ticket, latest.seq)}
              />
            ) : (
              <Button size="lg" className="h-10 max-md:h-11" data-testid="explore-button" disabled={explore.isPending} onClick={() => explore.mutate()}>
                {explore.isPending ? <LoaderCircleIcon className="animate-spin" /> : <SparklesIcon />} Explore this repo
              </Button>
            )
          }
        >
          An agent reads your code and drafts checks, agents and a factory tailored to this repository. You review the draft before anything runs.
        </OptionCard>

        <OptionCard
          testId="onboarding-default"
          icon={<LayoutTemplateIcon className="size-5" />}
          title="Use the default template"
          footer={
            <>
              <Button size="lg" variant="outline" className="h-10 max-md:h-11" data-testid="use-default" disabled={useDefault.isPending} onClick={() => useDefault.mutate()}>
                {useDefault.isPending && <LoaderCircleIcon className="animate-spin" />} Use the default template
              </Button>
              {activationError && (
                <div role="alert" className="rounded-lg bg-status-fail/8 p-3 text-sm ring-1 ring-status-fail/25 ring-inset" data-testid="activation-error">
                  <p className="font-medium text-status-fail">{activationError.detail || 'The factory is not valid yet.'}</p>
                  <ul className="mt-1.5 list-disc space-y-1 pl-4 text-xs text-muted-foreground">
                    {activationError.issues.map((i, k) => (
                      <li key={k}><span className="font-medium text-foreground/80">{i.severity}</span> · {i.message}</li>
                    ))}
                  </ul>
                </div>
              )}
            </>
          }
        >
          A ready-made flow: plan, code, run checks, then parallel reviews before a pull request opens. A good way to see the board working.
        </OptionCard>
      </div>

      <p className="text-center text-sm text-muted-foreground">
        Already have one in mind?{' '}
        <Link to={repoPath(repo, '/factories')} className={cn(buttonVariants({ variant: 'link' }), 'h-auto p-0 text-sm')}>Choose another factory</Link>
      </p>
    </div>
  )
}
