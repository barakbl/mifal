import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeftIcon, BugIcon, FileDiffIcon, LoaderCircleIcon, RocketIcon, ShieldAlertIcon, ShieldCheckIcon, SparklesIcon, TriangleAlertIcon, UndoIcon, ActivityIcon, CheckCheckIcon } from 'lucide-react'
import { useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { toast } from 'sonner'
import { ConfirmSheet, isYes } from '@/components/confirm-sheet'
import { SiteHeader } from '@/components/site-header'
import { TAB_BAR_PAD } from '@/components/mobile-tab-bar'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { usePageTitle } from '@/hooks/use-page-title'
import { api, qk } from '@/lib/api/client'
import type {
  DeployAgentResult, DeployAgentTask, DeployCommit, DeployJob, DeployLiveCheck, DeployManagerView, DeployRelease, DeployRisk, DeployRiskLevel, DeploySummary,
} from '@/lib/api/types'
import { formatRelative } from '@/lib/format-run'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { DeployChat } from './DeployChat'
import { DeployConfirm } from './DeployConfirm'
import { JobPanel, Pill, ReleasePanel, short } from './DeployShared'

const RANK: Record<DeployRiskLevel, number> = { low: 0, medium: 1, high: 2 }
const overallOf = (risks: DeployRisk[]): DeployRiskLevel => risks.reduce<DeployRiskLevel>((m, r) => (RANK[r.level] > RANK[m] ? r.level : m), 'low')

/**
 * "Never older over newer": the live version is unknown or on another line of history than this commit. Both commits and
 * what would be lost are shown, and the deploy waits for its own typed yes (the sandbox warning's yes does not count).
 * A commit the live one already contains cannot be deployed at all.
 */
function LiveCheckBlock({ check, sha, value, onChange, disabled }: { check: DeployLiveCheck; sha: string; value: string; onChange: (v: string) => void; disabled: boolean }) {
  if (check.relation === 'newer') return null
  if (check.relation === 'contained') {
    return (
      <p id="deploy-live-check" role="alert" data-testid="deploy-live-contained" className="flex items-start gap-1.5 text-sm text-status-warn-text">
        <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden />
        <span className="min-w-0 break-words">{short(sha)} is already live{check.live_release ? ` (release ${check.live_release})` : ''}. Nothing is deployed; use Rollback to go back.</span>
      </p>
    )
  }
  const unknown = check.relation === 'unknown'
  return (
    <section id="deploy-live-check" data-testid="deploy-live-check" data-relation={check.relation} aria-label="What is live" className="space-y-2 rounded-xl border border-status-warn/40 bg-status-warn/5 p-3 text-sm sm:p-4">
      <p className="flex items-start gap-1.5 font-medium text-status-warn-text">
        <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden />
        <span className="min-w-0 break-words">{unknown ? 'mifal cannot tell what is live.' : 'The live version is on another line of history than this commit.'}</span>
      </p>
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1">
        <dt className="text-muted-foreground">Live now</dt>
        <dd data-testid="deploy-live-sha" className="min-w-0 break-words font-mono">{check.live_sha ? short(check.live_sha) : 'unknown'}{check.live_release ? ` · ${check.live_release}` : ''}</dd>
        <dt className="text-muted-foreground">This deploy</dt>
        <dd data-testid="deploy-live-new" className="min-w-0 break-words font-mono">{short(sha)}</dd>
      </dl>
      {unknown && check.reason ? <p className="break-words text-xs text-muted-foreground">{check.reason}</p> : null}
      {check.lost.length ? (
        <div data-testid="deploy-live-lost">
          <p className="text-xs font-medium">Live now, and would be lost:</p>
          <ul className="mt-1 space-y-0.5 text-xs">
            {check.lost.map((c) => <li key={c.sha} className="min-w-0 break-words"><code className="font-mono">{short(c.sha)}</code> {c.subject}</li>)}
          </ul>
        </div>
      ) : null}
      <label className="block space-y-1">
        <span className="text-xs font-medium">Type “yes” to deploy anyway</span>
        <Input
          data-testid="deploy-live-yes"
          aria-label="Type yes to deploy although the live version is not known to be older"
          autoComplete="off" autoCapitalize="none" spellCheck={false} placeholder="yes"
          value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)}
          className="h-9 max-md:h-11"
        />
      </label>
    </section>
  )
}

/** one red line per reason a commit is risky; the suggestion to lower the risk is part of the line */
function RiskLines({ risks }: { risks: DeployRisk[] }) {
  return (
    <ul className="mt-1 space-y-1" data-testid="deploy-risk-lines" aria-label="Risks in this commit">
      {risks.map((r) => (
        <li key={r.source + r.why} data-level={r.level} className="flex items-start gap-1.5 border-l-2 border-status-fail bg-status-fail/10 py-1 pl-2 pr-2 text-xs text-status-fail-text">
          <ShieldAlertIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          <span className="min-w-0 break-words">
            {r.why}
            {r.mitigation ? <span data-testid="deploy-risk-fix" className="block font-medium">To lower the risk: {r.mitigation}</span> : null}
          </span>
        </li>
      ))}
    </ul>
  )
}

function CommitRow({ c, on, risks, locked, onToggle }: { c: DeployCommit; on: boolean; risks: DeployRisk[]; locked: boolean; onToggle: () => void }) {
  return (
    <li data-testid={`deploy-commit-${short(c.sha)}`} data-risky={risks.length > 0} className={cn('flex items-start gap-3 p-3 sm:px-4', risks.length > 0 && 'bg-status-fail/5', !on && 'opacity-60')}>
      <input
        type="checkbox"
        data-testid={`deploy-toggle-commit-${short(c.sha)}`}
        className="mt-1 size-4 shrink-0 max-md:size-5"
        checked={on}
        disabled={locked}
        onChange={onToggle}
        aria-label={`Include ${short(c.sha)} ${c.subject}`}
      />
      <div className="min-w-0 flex-1 space-y-1">
        <p className="break-words text-sm font-medium">{c.subject}</p>
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
          <code className="font-mono">{short(c.sha)}</code>
          {c.ticket ? <span>#{c.ticket}</span> : null}
          {c.at ? <span>{formatRelative(c.at)}</span> : null}
          {c.verified ? <Pill tone="ok">Verified</Pill> : null}
          {!on ? <Pill tone="muted">Without</Pill> : null}
        </p>
        {risks.length ? <RiskLines risks={risks} /> : null}
      </div>
    </li>
  )
}

function SummaryBlock({ summary, agent }: { summary: DeploySummary; agent: boolean }) {
  const none = !summary.features.length && !summary.fixes.length
  return (
    <section data-testid="deploy-summary" aria-label="Summary of this deployment" className="space-y-2 rounded-xl border p-4">
      <h2 className="flex items-center gap-2 text-sm font-medium">Summary {agent ? <Pill tone="muted">by the agent</Pill> : null}</h2>
      {none ? <p className="text-sm text-muted-foreground">No features or fixes were found in these commits.</p> : null}
      {summary.features.length ? (
        <div>
          <h3 className="mb-1 flex items-center gap-1.5 text-xs font-medium text-muted-foreground"><SparklesIcon className="size-3.5" aria-hidden />New features</h3>
          <ul data-testid="deploy-features" className="list-disc space-y-0.5 pl-5 text-sm">{summary.features.map((f) => <li key={f} className="break-words">{f}</li>)}</ul>
        </div>
      ) : null}
      {summary.fixes.length ? (
        <div>
          <h3 className="mb-1 flex items-center gap-1.5 text-xs font-medium text-muted-foreground"><BugIcon className="size-3.5" aria-hidden />Bug fixes</h3>
          <ul data-testid="deploy-fixes" className="list-disc space-y-0.5 pl-5 text-sm">{summary.fixes.map((f) => <li key={f} className="break-words">{f}</li>)}</ul>
        </div>
      ) : null}
    </section>
  )
}

const TASKS: { task: DeployAgentTask; label: string; icon: typeof FileDiffIcon }[] = [
  { task: 'summary', label: 'Summarize', icon: SparklesIcon },
  { task: 'risk', label: 'Risk report', icon: ShieldAlertIcon },
  { task: 'rollback', label: 'Check the rollback plan', icon: UndoIcon },
  { task: 'monitor', label: 'What to monitor', icon: ActivityIcon },
  { task: 'diff', label: 'Diff of all files', icon: FileDiffIcon },
]

function AgentResultView({ result }: { result: DeployAgentResult }) {
  return (
    <div data-testid={`deploy-agent-${result.task}`} className="space-y-2 rounded-lg border p-3 text-sm">
      {result.reply ? <p className="whitespace-pre-wrap break-words">{result.reply}</p> : null}
      {result.task === 'rollback' ? (
        result.rollback_gaps.length ? (
          <ul data-testid="deploy-rollback-gaps" className="space-y-1">
            {result.rollback_gaps.map((g) => <li key={g} className="flex items-start gap-1.5 text-status-warn-text"><TriangleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden /><span className="break-words">{g}</span></li>)}
          </ul>
        ) : <p data-testid="deploy-rollback-ok" className="text-status-ok-text">No gaps found in the rollback plan.</p>
      ) : null}
      {result.task === 'monitor' && result.monitor.length ? (
        <ul data-testid="deploy-monitor" className="list-disc space-y-0.5 pl-5">{result.monitor.map((m) => <li key={m} className="break-words">{m}</li>)}</ul>
      ) : null}
      {result.task === 'diff' ? (
        <>
          <ul data-testid="deploy-files" className="space-y-0.5 font-mono text-xs">
            {result.files.map((f) => (
              <li key={f.path} className="flex flex-wrap gap-x-2"><span className="break-all">{f.path}</span><span className="text-status-ok-text">+{f.added}</span><span className="text-status-fail-text">−{f.deleted}</span></li>
            ))}
          </ul>
          <details>
            <summary className="cursor-pointer text-xs font-medium text-muted-foreground max-md:flex max-md:items-center">Full diff{result.truncated ? ' (cut: too long)' : ''}</summary>
            <pre data-testid="deploy-patch" className="mt-1 max-h-[32rem] overflow-auto whitespace-pre rounded-lg border bg-muted/40 p-2 font-mono text-xs">{result.patch}</pre>
          </details>
        </>
      ) : null}
    </div>
  )
}

export default function DeploymentPage() {
  const repo = useRepoId()
  const { sha = '' } = useParams<{ sha: string }>()
  usePageTitle([`Deploy ${short(sha)}`, repo])
  const qc = useQueryClient()
  const navigate = useNavigate()
  const q = useQuery<DeployManagerView>({
    queryKey: qk.deploy(repo),
    queryFn: () => api.getDeploy(repo),
    refetchInterval: (query) => (query.state.data?.locked || query.state.data?.job?.state === 'running' ? 2000 : false),
    refetchOnWindowFocus: false,
  })
  const view = q.data
  const running = view?.job?.state === 'running'
  const locked = !!view && (view.locked || running)
  const jobKey = view?.job ? `${view.job.id}:${view.job.state}` : ''
  const release = useQuery<DeployRelease>({
    queryKey: [...qk.deployRelease(repo, sha), jobKey],
    queryFn: () => api.getDeployRelease(repo, sha),
    enabled: !!sha,
    refetchOnWindowFocus: false,
  })
  const lastRel = useRef<DeployRelease | undefined>(undefined)
  if (release.data) lastRel.current = release.data
  // once this deploy lands the commit is no longer pending and the release query fails: keep the last good data
  const rel = release.data ?? lastRel.current
  const nowDeployed = release.isError && !!lastRel.current
  const [off, setOff] = useState<ReadonlySet<string>>(new Set())
  const exclude = [...off]
  const [results, setResults] = useState<Partial<Record<DeployAgentTask, DeployAgentResult>>>({})
  const [confirming, setConfirming] = useState(false)
  const [liveYes, setLiveYes] = useState('')
  const [marking, setMarking] = useState(false)
  const [picked, setPicked] = useState('')

  const agent = useMutation({
    mutationFn: (task: DeployAgentTask) => api.runDeployAgent(repo, sha, task, exclude),
    onSuccess: (res) => setResults((r) => ({ ...r, [res.task]: res })),
    onError: (e: Error) => toast.error('The deployment agent could not answer', { description: e.message }),
  })
  const after = (job: DeployJob) => { setConfirming(false); qc.setQueryData<DeployManagerView | undefined>(qk.deploy(repo), (v) => (v ? { ...v, job, locked: true } : v)) }
  const verify = useMutation({
    mutationFn: () => api.startDeployVerify(repo, sha, exclude, sandboxPick === view?.default_sandbox ? '' : sandboxPick),
    onSuccess: after,
    onError: (e: Error) => toast.error('Could not start the verify', { description: e.message }),
  })
  const deploy = useMutation({
    mutationFn: (typed: string) => api.startDeploy(repo, sha, exclude, typed, liveYes),
    onSuccess: after,
    onError: (e: Error) => { setConfirming(false); toast.error('Could not start the deploy', { description: e.message }) },
  })

  // the picker lists the sandboxes; the default one is preselected
  const sandboxPick = picked && view?.sandboxes.some((s) => s.name === picked) ? picked : (view?.default_sandbox ?? '')

  const mark = useMutation({
    mutationFn: () => api.markDeployed(repo, sha, exclude),
    onSuccess: () => {
      setMarking(false)
      toast.success(`${short(sha)} is marked as deployed`)
      void qc.invalidateQueries({ queryKey: qk.deploy(repo) })
      navigate(repoPath(repo, '/deploy'))
    },
    onError: (e: Error) => { setMarking(false); toast.error('Could not mark the commit as deployed', { description: e.message }) },
  })

  // the agent's risk report replaces the fixed rules' list (it carries them too)
  const risks = results.risk?.risks ?? rel?.risks ?? []
  const overall = overallOf(risks) // a commit marked “without” still ships, so it still counts
  const summary = results.summary?.summary ?? rel?.summary
  const configured = view?.configured ?? false
  const verified = !!rel?.verified
  const live = rel?.live_check
  const liveNeedsYes = live?.relation === 'diverged' || live?.relation === 'unknown'
  const liveBlocks = live?.relation === 'contained' || (liveNeedsYes && !isYes(liveYes))
  const canDeploy = !!view && configured && !locked && !view.deploys_paused && !!rel && !deploy.isPending && !liveBlocks
  const pickedSandbox = view?.sandboxes.find((s) => s.name === sandboxPick)
  const pickedBroken = pickedSandbox?.status === 'broken'
  const canVerify = !!view && view.sandbox_configured && !locked && !!rel && !verify.isPending && !pickedBroken
  const deployWhy = !view ? undefined : !configured ? 'deploy-not-configured' : view.deploys_paused ? 'deploy-paused' : locked ? 'deploy-locked' : liveBlocks ? 'deploy-live-check' : undefined
  const verifyWhy = !view ? undefined : locked ? 'deploy-locked' : !view.sandbox_configured ? 'deploy-no-sandbox' : undefined
  const toggle = (s: string) => setOff((cur) => { const n = new Set(cur); if (n.has(s)) n.delete(s); else n.add(s); return n })

  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className={cn('mx-auto max-w-4xl space-y-5 px-4 py-8 sm:px-6 sm:py-10', TAB_BAR_PAD)}>
        <div className="flex flex-wrap items-center gap-3">
          <Link to={repoPath(repo, '/deploy')} data-testid="deployment-back" className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
            <ArrowLeftIcon className="size-4" aria-hidden />Deploy
          </Link>
          <h1 className="flex min-w-0 flex-1 items-center gap-2 text-xl font-semibold"><RocketIcon className="size-5 shrink-0 text-muted-foreground" aria-hidden />Deployment <code className="font-mono text-base text-muted-foreground">{short(sha)}</code></h1>
        </div>
        {release.isPending || q.isPending ? (
          <div className="space-y-2" aria-busy="true" aria-label="Loading the deployment" data-testid="deploy-skeleton">
            {[0, 1, 2].map((i) => <Skeleton key={i} className="h-24 w-full rounded-xl" />)}
          </div>
        ) : nowDeployed && view ? (
          <>
            <p role="status" data-testid="deploy-now-deployed" className="text-sm text-muted-foreground">This commit is no longer waiting: it has been deployed (or prod has moved past it). The result of the job is below.</p>
            {view.job ? <JobPanel repo={repo} job={view.job} sandboxes={view.sandboxes} /> : null}
            <Link to={repoPath(repo, '/deploy')} className="inline-block text-sm font-medium text-brand underline-offset-2 hover:underline max-md:inline-flex max-md:items-center">Back to Deploy</Link>
          </>
        ) : release.isError || !rel || q.isError || !view ? (
          <p role="alert" data-testid="deploy-release-error" className="break-words text-sm text-status-fail-text">Couldn’t read this deployment: {((release.error ?? q.error) as Error | null)?.message ?? 'unknown error'}</p>
        ) : (
          <>
            <p className="text-sm break-words text-muted-foreground" data-testid="deployment-intro">
              Deploying <span className="font-medium text-foreground">{rel.commit.subject}</span> puts {rel.commits.length} commit{rel.commits.length === 1 ? '' : 's'} in prod
              {rel.last_deployed ? <>, after <code className="font-mono">{short(rel.last_deployed.sha)}</code>, the last deployed commit</> : null}.
            </p>
            {view.deploys_paused ? <p role="alert" id="deploy-paused" data-testid="deploy-paused" className="text-sm text-status-warn-text">All deploys are paused (Global settings).</p> : null}
            {locked ? <p role="status" id="deploy-locked" data-testid="deploy-locked" className="text-sm text-muted-foreground">A {view.job?.kind ?? 'deploy'} is running: this screen is locked until it finishes.</p> : null}

            <section aria-label="Commits in this deployment" className="space-y-2">
              <h2 className="text-sm font-medium">Commits <span className="font-normal text-muted-foreground">(newest first)</span></h2>
              <ul data-testid="deploy-commits" className="divide-y overflow-hidden rounded-xl border">
                {rel.commits.map((c) => (
                  <CommitRow key={c.sha} c={c} on={!off.has(c.sha)} locked={locked} risks={risks.filter((r) => r.sha === c.sha)} onToggle={() => toggle(c.sha)} />
                ))}
              </ul>
              <p data-testid="deploy-without-caption" className="text-xs text-muted-foreground">
                Unchecking a commit (“without”) only records the choice with the deployment and gives it to the agent. The deploy still ships every commit up to {short(sha)}.
              </p>
              {off.size ? (
                <p data-testid="deploy-without-note" className="flex items-start gap-1.5 text-xs text-status-warn-text">
                  <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden />
                  {off.size} commit{off.size === 1 ? ' is' : 's are'} marked “without” and will still ship. To leave a commit out, pick an older one.
                </p>
              ) : null}
            </section>

            <section data-testid="deploy-overall-risk" data-level={overall} aria-label="Overall risk" className={cn('space-y-1 rounded-xl border p-4', overall === 'high' && 'border-status-fail/30 bg-status-fail/5')}>
              <h2 className="flex flex-wrap items-center gap-2 text-sm font-medium">
                Overall risk <Pill tone={overall === 'high' ? 'fail' : overall === 'medium' ? 'warn' : 'ok'} testId="deploy-overall-level">{overall}</Pill>
              </h2>
              <p role="status" data-testid="deploy-risk-summary" className="text-sm text-muted-foreground">
                {risks.length
                  ? `${risks.length} risk${risks.length === 1 ? '' : 's'} found in ${new Set(risks.map((r) => r.sha)).size} of ${rel.commits.length} commit${rel.commits.length === 1 ? '' : 's'}. Each one is marked in red above.${off.size ? ' Commits marked “without” still ship, so they count.' : ''}`
                  : 'No risky change was found by the risk check. Run the risk report for the agent’s view.'}
              </p>
              {results.risk?.reply ? <p data-testid="deploy-risk-report" className="whitespace-pre-wrap break-words pt-1 text-sm">{results.risk.reply}</p> : null}
            </section>

            {summary ? <SummaryBlock summary={summary} agent={!!results.summary?.summary} /> : null}
            <ReleasePanel release={rel} hideKinds={['unverified']} />

            <section data-testid="deploy-agent" aria-label="Deployment agent" className="space-y-3 rounded-xl border p-4">
              <h2 className="text-sm font-medium">Deployment agent</h2>
              <p className="text-xs text-muted-foreground">Reads this deployment and reports. It never deploys or changes anything.</p>
              <div className="flex flex-wrap gap-2">
                {TASKS.map(({ task, label, icon: Icon }) => (
                  <Button key={task} type="button" variant="outline" size="sm" data-testid={`deploy-task-${task}`} disabled={agent.isPending} onClick={() => agent.mutate(task)}>
                    {agent.isPending && agent.variables === task ? <LoaderCircleIcon className="size-4 motion-safe:animate-spin" aria-hidden /> : <Icon className="size-4" aria-hidden />}
                    {label}
                  </Button>
                ))}
              </div>
              {TASKS.filter(({ task }) => results[task]).map(({ task }) => <AgentResultView key={task} result={results[task] as DeployAgentResult} />)}
            </section>

            <DeployChat repo={repo} sha={sha} exclude={exclude} />

            <div data-testid="deploy-actions" className="space-y-2">
              {live ? <LiveCheckBlock check={live} sha={sha} value={liveYes} onChange={setLiveYes} disabled={locked} /> : null}
              {!verified && configured ? <p data-testid="deploy-unverified" className="flex items-start gap-1.5 text-xs text-status-warn-text"><TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden />This commit has not been verified in a sandbox. Deploying it needs you to type “yes”.</p> : null}
              {!configured ? (
                <div data-testid="deploy-not-configured" id="deploy-not-configured" className="space-y-1 text-sm text-muted-foreground">
                  <p>No deployment is configured for this repo.</p>
                  {view.problems.length > 0 ? (
                    <ul data-testid="deploy-problems" className="list-disc space-y-0.5 pl-5">
                      {view.problems.map((p) => <li key={p} className="break-words">{p}</li>)}
                    </ul>
                  ) : null}
                  <Link to={`${repoPath(repo, '/settings')}#production`} data-testid="deploy-settings-link" className="inline-block font-medium text-brand underline-offset-2 hover:underline max-md:inline-flex max-md:items-center">Set it up in the repo settings</Link>
                </div>
              ) : null}
              <div className="flex flex-wrap items-center gap-2">
                {view.sandboxes.length > 1 ? (
                  <select
                    data-testid="deploy-sandbox-picker"
                    aria-label="Sandbox to verify in"
                    value={sandboxPick}
                    disabled={locked}
                    onChange={(e) => setPicked(e.target.value)}
                    aria-invalid={pickedBroken || undefined}
                    className="h-9 rounded-lg border border-input bg-transparent px-2 text-base transition-colors outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:opacity-50 md:text-sm dark:bg-input/30 dark:[&>option]:bg-popover max-md:h-11"
                  >
                    {view.sandboxes.map((s) => <option key={s.name} value={s.name} disabled={s.status === 'broken' && s.name !== sandboxPick}>{s.name}{s.default ? ' (default)' : ''}{s.status === 'busy' ? ' · busy' : s.status === 'broken' ? ' · broken' : ''}</option>)}
                  </select>
                ) : null}
                <Button type="button" variant="outline" data-testid="deploy-verify" disabled={!canVerify} aria-describedby={verifyWhy} onClick={() => verify.mutate()}>
                  <ShieldCheckIcon className="size-4" aria-hidden />{view.sandboxes.length > 1 && sandboxPick ? `Verify in ${sandboxPick}` : 'Verify in a sandbox'}
                </Button>
                {pickedBroken ? (
                  <p role="alert" data-testid="deploy-sandbox-broken" className="basis-full break-words text-xs text-status-fail-text">
                    Sandbox {sandboxPick} is broken: {pickedSandbox?.problems[0] ?? 'it cannot start'}. Fix it in the repo settings or pick another.
                  </p>
                ) : null}
                {!confirming ? (
                  <Button type="button" data-testid="deploy-go" disabled={!canDeploy} aria-describedby={deployWhy} onClick={() => setConfirming(true)}>
                    <RocketIcon className="size-4" aria-hidden />Deploy
                  </Button>
                ) : verified ? (
                  <>
                    <Button type="button" data-testid="deploy-confirm" disabled={!canDeploy} aria-describedby={deployWhy} onClick={() => deploy.mutate('')}>
                      <RocketIcon className="size-4" aria-hidden />Deploy {short(sha)} to prod
                    </Button>
                    <Button type="button" variant="ghost" onClick={() => setConfirming(false)}>Cancel</Button>
                  </>
                ) : null}
                <Button type="button" variant="outline" data-testid="deploy-mark" disabled={locked || !rel || mark.isPending || marking} onClick={() => setMarking(true)}>
                  <CheckCheckIcon className="size-4" aria-hidden />Mark as deployed
                </Button>
              </div>
              {marking ? (
                <ConfirmSheet
                  open
                  testId="deploy-mark-confirm"
                  title="Are you sure?"
                  description={<>This records {short(sha)}{rel && rel.commits.length > 1 ? <> and the {rel.commits.length - 1} commit{rel.commits.length - 1 === 1 ? '' : 's'} before it</> : null} as deployed. Nothing is deployed and no command runs.</>}
                  confirmLabel="Yes, mark as deployed"
                  confirmTestId="deploy-mark-yes"
                  cancelTestId="deploy-mark-cancel"
                  pending={mark.isPending}
                  onConfirm={() => mark.mutate()}
                  onCancel={() => setMarking(false)}
                />
              ) : null}
              {confirming && !verified ? (
                <DeployConfirm sha={sha} busy={deploy.isPending} disabled={!canDeploy} onConfirm={(typed) => deploy.mutate(typed)} onCancel={() => setConfirming(false)} />
              ) : null}
              {!view.sandbox_configured ? (
                <p data-testid="deploy-no-sandbox" id="deploy-no-sandbox" className="text-xs text-muted-foreground">
                  No sandbox is configured, so Verify is off.{' '}
                  <Link to={`${repoPath(repo, '/settings')}#sandboxes`} data-testid="deploy-sandbox-settings-link" className="font-medium text-brand underline-offset-2 hover:underline touch-target-inline">Set one up in the repo settings</Link>
                </p>
              ) : null}
            </div>
            {view.job ? <JobPanel repo={repo} job={view.job} sandboxes={view.sandboxes} /> : null}
          </>
        )}
      </main>
    </div>
  )
}
