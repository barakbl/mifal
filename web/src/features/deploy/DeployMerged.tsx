// "Deploy all merged": the one button of a repo (docs/prod.md). A deploy always ships everything up to a commit, so
// there is one button, not one per ticket: it deploys the newest merged commit once for every waiting ticket.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Loader2Icon, RocketIcon, TriangleAlertIcon } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'
import { TypedYesConfirm } from '@/components/confirm-sheet'
import { Button } from '@/components/ui/button'
import { api } from '@/lib/api/client'
import type { DeployMergedView, MergedAction, MergedRisk, MergedTicket } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'

const short = (sha: string | null | undefined) => (sha ? sha.slice(0, 7) : '')
const list = (numbers: number[]) => numbers.map((n) => `#${n}`).join(', ')
const WAIT_NOTE: Partial<Record<MergedTicket['wait_for'], string>> = {
  rolled_back: 'Was live and was rolled back',
  live_unknown: 'Live version unknown',
}

const RISK_TONE: Record<MergedRisk, string> = {
  low: 'bg-status-ok/12 text-foreground ring-status-ok/25',
  medium: 'bg-status-warn/15 text-foreground ring-status-warn/30',
  high: 'bg-status-fail/12 text-status-fail-text ring-status-fail/30',
}

export const deployMergedKey = (repo: string) => ['repo', repo, 'deploy-merged'] as const

export function useDeployMerged() {
  const repo = useRepoId()
  return useQuery({
    queryKey: deployMergedKey(repo),
    queryFn: () => api.getDeployMerged(repo),
    refetchInterval: 5000,
  })
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-0.5">
      <dt className="text-[11px] text-muted-foreground">{label}</dt>
      <dd className="min-w-0 break-words font-mono text-xs text-foreground">{children}</dd>
    </div>
  )
}

function Waiting({ view }: { view: DeployMergedView }) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const [askYes, setAskYes] = useState(false)
  const press = useMutation({
    mutationFn: (confirm: string) => api.deployMerged(repo, view.expect, confirm),
    onSuccess: (r) => {
      setAskYes(false)
      toast.success(`Deploying ${list(r.tickets)}`)
    },
    onError: (e: Error) => toast.error('Could not start the deploy', { description: e.message }),
    onSettled: () => void qc.invalidateQueries({ queryKey: deployMergedKey(repo) }),
  })
  const n = view.tickets.length
  const blocked = view.blocked
  return (
    <>
      <h3 className="text-sm font-semibold" data-testid="deploy-merged-title">
        {n} merged {n === 1 ? 'ticket goes' : 'tickets go'} live: {list(view.tickets.map((t) => t.number))}
      </h3>
      <dl className="grid grid-cols-2 gap-x-3 gap-y-2 max-sm:grid-cols-1" data-testid="deploy-merged-facts">
        <Fact label="Live now">{view.live.known ? `${view.live.release || 'release'} · ${short(view.live.sha)}` : 'unknown'}</Fact>
        <Fact label="New version">{short(view.target?.sha)}{view.target?.subject ? ` · ${view.target.subject}` : ''}</Fact>
        <Fact label="Highest risk">
          <span className={cn('inline-flex rounded-full px-1.5 py-px font-sans text-[11px] font-medium ring-1 ring-inset', RISK_TONE[view.risk])} data-testid="deploy-merged-risk">{view.risk}</span>
        </Fact>
        {view.other_commits > 0 && <Fact label="Also in it">{view.other_commits} other commit{view.other_commits === 1 ? '' : 's'}</Fact>}
      </dl>
      {view.tickets.some((t) => WAIT_NOTE[t.wait_for]) && (
        <ul className="flex flex-col gap-0.5 text-xs text-foreground/80" data-testid="deploy-merged-notes">
          {view.tickets.filter((t) => WAIT_NOTE[t.wait_for]).map((t) => (
            <li key={t.number}>#{t.number}: {WAIT_NOTE[t.wait_for]}</li>
          ))}
        </ul>
      )}
      {(view.held?.length ?? 0) > 0 && (
        <p className="flex items-start gap-1.5 text-xs text-status-warn-text" data-testid="deploy-merged-held">
          <TriangleAlertIcon className="mt-px size-3.5 shrink-0" aria-hidden />
          <span>Also goes live, its sandbox test did not pass: {list(view.held!.map((t) => t.number))}. You type yes to deploy it.</span>
        </p>
      )}
      {view.needs_yes && (
        <p className="flex items-start gap-1.5 text-xs text-status-warn-text" data-testid="deploy-merged-unknown">
          <TriangleAlertIcon className="mt-px size-3.5 shrink-0" aria-hidden />
          <span>
            {view.relation === 'diverged' ? 'The live version is on another line of history than the new one.' : view.relation === 'unknown' ? 'mifal cannot tell what is live.' : 'Check what goes live with it.'} Check both before you deploy.
          </span>
        </p>
      )}
      {blocked && <p className="text-xs text-muted-foreground" data-testid="deploy-merged-blocked">{blocked.text}</p>}
      <Button
        data-testid="deploy-merged-button"
        disabled={press.isPending || blocked !== null}
        onClick={() => (view.needs_yes ? setAskYes(true) : press.mutate(''))}
        className="h-9 w-full max-md:h-11"
      >
        {press.isPending ? <Loader2Icon className="animate-spin" /> : <RocketIcon />} Deploy all merged
      </Button>
      <TypedYesConfirm
        open={askYes}
        title={view.relation === 'newer' ? 'Deploy tickets whose sandbox test did not pass?' : 'Deploy without knowing what is live?'}
        description={
          <span data-testid="deploy-merged-compare">
            Live: <code className="font-mono">{view.live.sha ? short(view.live.sha) : 'unknown'}</code>. New: <code className="font-mono">{short(view.target?.sha)}</code>.
            {view.lost.length > 0 && ` This would lose ${view.lost.length} live commit${view.lost.length === 1 ? '' : 's'}: ${view.lost.map((c) => c.subject || short(c.sha)).join('; ')}.`}
          </span>
        }
        confirmLabel="Deploy anyway"
        pendingLabel="Starting…"
        tone="destructive"
        pending={press.isPending}
        inputTestId="deploy-merged-yes"
        confirmTestId="deploy-merged-confirm"
        onConfirm={(typed) => press.mutate(typed)}
        onCancel={() => setAskYes(false)}
      />
    </>
  )
}

function Failed({ view }: { view: DeployMergedView }) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const failed = view.failed!
  const [fix, setFix] = useState<number | null>(failed.suggested_fix)
  const decide = useMutation({
    mutationFn: (action: MergedAction) => api.decideDeployMerged(repo, failed.id, action, fix),
    onSuccess: () => toast.success('Done'),
    onError: (e: Error) => toast.error('Could not do that', { description: e.message }),
    onSettled: () => void qc.invalidateQueries({ queryKey: deployMergedKey(repo) }),
  })
  const ask = (action: MergedAction, text: string) => {
    if (window.confirm(text)) decide.mutate(action)
  }
  return (
    <>
      <h3 className="text-sm font-semibold text-status-fail-text">The deploy of {list(failed.tickets)} failed</h3>
      <p className="break-words text-xs text-muted-foreground" data-testid="deploy-merged-error">{failed.error}</p>
      {failed.tickets.length > 1 && (
        <label className="flex flex-col gap-1 text-xs">
          <span className="text-muted-foreground">The ticket to fix</span>
          <select
            data-testid="deploy-merged-fix"
            value={fix ?? ''}
            onChange={(e) => setFix(e.target.value ? Number(e.target.value) : null)}
            className="h-9 rounded-md border bg-background px-2 text-sm max-md:h-11"
          >
            <option value="">None</option>
            {failed.tickets.map((t) => <option key={t} value={t}>#{t}{t === failed.suggested_fix ? ' (highest risk)' : ''}</option>)}
          </select>
        </label>
      )}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="outline" data-testid="deploy-merged-rollback" disabled={decide.isPending} className="h-8 max-md:h-11"
          onClick={() => ask('rollback', 'Roll prod back to the last verified release?')}>Roll back</Button>
        {failed.toggle && (
          <Button size="sm" variant="outline" data-testid="deploy-merged-toggle" disabled={decide.isPending} className="h-8 max-md:h-11"
            onClick={() => ask('toggle_off', `Switch ${failed.toggle} off in prod?`)}>Toggle off</Button>
        )}
        <Button size="sm" variant="outline" data-testid="deploy-merged-keep" disabled={decide.isPending} className="h-8 max-md:h-11"
          onClick={() => ask('keep', 'Keep this version live?')}>Keep it live</Button>
      </div>
    </>
  )
}

/** The Deploy all merged block: at the top of the Deploying column and of the Deploy page. */
export function DeployMerged({ className }: { className?: string }) {
  const { data: view } = useDeployMerged()
  if (!view || !view.configured || view.state === 'empty') return null
  return (
    <section
      aria-label="Deploy all merged"
      data-testid="deploy-merged"
      data-state={view.state}
      className={cn('flex min-w-0 flex-col gap-2 rounded-xl border border-node-prod/30 bg-node-prod/8 p-3', className)}
    >
      {view.failed && view.state !== 'failed' && <Failed view={view} />}
      {view.state === 'waiting' && <Waiting view={view} />}
      {view.state === 'running' && view.running && (
        <>
          <h3 className="text-sm font-semibold" data-testid="deploy-merged-running">
            <Loader2Icon className="mr-1 inline size-3.5 animate-spin" aria-hidden />
            Deploying {view.running.tickets.length > 0 ? list(view.running.tickets) : view.running.sha.slice(0, 7)}
          </h3>
          <p className="text-xs text-muted-foreground">Step: {view.running.step}</p>
          {view.next.length > 0 && (
            <p className="text-xs text-foreground/80" data-testid="deploy-merged-next">
              Merged after you pressed: {list(view.next)} goes live with the next deploy.
            </p>
          )}
          {view.tickets.length > 0 && <p className="text-xs text-muted-foreground">Waiting for the next deploy: {list(view.tickets.map((t) => t.number))}</p>}
        </>
      )}
      {view.state === 'failed' && view.failed && <Failed view={view} />}
      {view.state === 'failed' && view.tickets.length > 0 && (
        <p className="text-xs text-muted-foreground" data-testid="deploy-merged-waiting-after-failed">
          {view.tickets.length} {view.tickets.length === 1 ? 'ticket waits' : 'tickets wait'} for the next deploy: {list(view.tickets.map((t) => t.number))}. Decide about the failed deploy first.
        </p>
      )}
    </section>
  )
}
