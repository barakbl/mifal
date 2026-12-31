import { Hint } from '@/components/hint'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CompassIcon, LoaderCircleIcon, PauseIcon, PlayIcon, SparklesIcon, TriangleAlertIcon } from 'lucide-react'
import { Link, useNavigate } from 'react-router'
import { toast } from 'sonner'
import { SiteHeader } from '@/components/site-header'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { GithubMark } from '@/features/repos/GithubMark'
import { tildify } from '@/features/repos/lib'
import { useRelocateRepoDialog } from '@/features/repos/RelocateRepoDialog'
import { RemoveRepoDialog } from '@/features/repos/RemoveRepoDialog'
import { isActive, useTypeMap } from '@/features/workflows/hooks'
import { api, qk } from '@/lib/api/client'
import type { RepoSettingsView, RepoSummary } from '@/lib/api/types'
import { WorkflowTypeIcon } from '@/lib/workflow-style'
import { repoPath, useRepoId, useRepos, useOptionalRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { DoctorPanel } from './DoctorPanel'
import { controlCls, describedBy, SettingRow, useFieldIds } from './fields'
import {
  DEFAULT_REPO_CONCURRENCY, fromRepoForm, INHERIT, isDirty, LIMIT_KEYS, SPECS, toRepoForm, validateRepo, type FormValues,
} from './forms'
import { FormSkeleton, LoadError, PageHeader, SaveBar, SectionCard, SectionNav, useHashScroll, useScrollSpy } from './layout'
import { DesignProfileSection } from './DesignProfileSection'
import { EnvSection } from './EnvSection'
import { ManagerAutoWarning } from './ManagerAutoWarning'
import { ManagerSection } from './ManagerSection'
import { managerFromRepoForm } from './managerForm'
import { MergeSection } from './MergeSection'
import { MoveModelsCard } from './MoveModelsCard'
import { ProductionSection } from './ProductionSection'
import { PublishSection } from './PublishSection'
import { SandboxesSection } from './SandboxesSection'
import { TipEffortRow } from './TipEffortRow'
import { TipModelRow } from './TipModelRow'
import { PlannerBoostRow } from './PlannerBoostRow'
import { effectiveTip } from './TipRow'
import { BrainApprovalRow, EffortRow, FollowUpCleanupRow, LabelsLockedRow, LearnRow, LocalTestsRow, MergeTestsRow, ModelRow, NumRow, AnswerFirstRow, ReuseAgentTestsRow, StackUmbrellasRow, TestsInRow, TextRow, WallRow, WebAccessRow, WebAskRow } from './rows'
import { usePageTitle } from '@/hooks/use-page-title'

const SECTIONS = [
  { id: 'github', label: 'GitHub' },
  { id: 'engine', label: 'Engine' },
  { id: 'limits', label: 'Limits & model' },
  { id: 'explorer', label: 'Explorer' },
  { id: 'skills', label: 'Skills' },
  { id: 'learning', label: 'Learning' },
  { id: 'umbrellas', label: 'Umbrellas' },
  { id: 'follow-ups', label: 'Follow-ups' },
  { id: 'labels', label: 'Labels' },
  { id: 'web-access', label: 'Web access' },
  { id: 'publish', label: 'Publish' },
  { id: 'tests', label: 'Tests' },
  { id: 'security', label: 'Security' },
  { id: 'brain', label: 'Brain' },
  { id: 'manager', label: 'Board manager' },
  { id: 'merge', label: 'Merge' },
  { id: 'env', label: 'Environment' },
  { id: 'sandboxes', label: 'Sandboxes' },
  { id: 'production', label: 'Production' },
  { id: 'design', label: 'Design' },
  { id: 'health', label: 'Health' },
  { id: 'danger', label: 'Danger zone' },
] as const

function RepoHeader({ repo }: { repo: RepoSummary }) {
  return (
    <PageHeader
      title={repo.name}
      description={
        <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
          <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-[11px]" data-testid="repo-id">{repo.id}</code>
          <Hint text={repo.path}><span className="min-w-0 truncate font-mono text-xs" data-testid="repo-path">{tildify(repo.path)}</span></Hint>
          {repo.github ? (
            <span className="inline-flex items-center gap-1.5 text-xs" data-testid="repo-github"><GithubMark className="size-3.5" />{repo.github}</span>
          ) : (
            <span className="text-xs">No GitHub remote</span>
          )}
        </div>
      }
    />
  )
}

/** Which active workflow takes an issue whose bare trigger label several workflows would claim (docs/workflows.md §4). */
function DefaultWorkflowRow({ repo, values, set }: { repo: string; values: FormValues; set: (k: string, v: string) => void }) {
  const f = useFieldIds()
  const workflows = useQuery({ queryKey: qk.workflows(repo), queryFn: () => api.listWorkflows(repo) })
  const types = useTypeMap()
  const active = (workflows.data ?? []).filter(isActive)
  const value = values.default_workflow ?? INHERIT
  // a stale default (deactivated or deleted since) stays visible so saving doesn't silently change it
  const stale = value !== INHERIT && !active.some((w) => w.meta.id === value)
  const items = [
    { value: INHERIT, label: 'First active dev workflow (auto)' },
    ...active.map((w) => ({ value: w.meta.id, label: w.meta.name })),
    ...(stale ? [{ value, label: `${value} (inactive)` }] : []),
  ]
  return (
    <SettingRow
      label="Default workflow"
      htmlFor={f.id}
      descId={f.descId}
      testId="row-default-workflow"
      help={
        <>
          Takes issues that carry a trigger label several workflows listen for.{' '}
          {workflows.isSuccess && active.length === 0 && <>No workflow is active yet. <Link className="underline underline-offset-2 touch-target-inline" to={repoPath(repo, '/workflows')}>Open workflows</Link>.</>}
        </>
      }
    >
      <Select value={value} items={items} disabled={workflows.isPending} onValueChange={(v) => set('default_workflow', v as string)}>
        <SelectTrigger id={f.id} data-testid="settings-default-workflow" aria-describedby={describedBy(f.descId, true, false)} className={cn('w-full', controlCls)}>
          <SelectValue>
            {(v: string) => {
              const w = active.find((x) => x.meta.id === v)
              return w ? <><WorkflowTypeIcon type={types.get(w.meta.type)} />{w.meta.name}</> : (items.find((i) => i.value === v)?.label ?? null)
            }}
          </SelectValue>
        </SelectTrigger>
        <SelectContent alignItemWithTrigger={false}>
          <SelectItem value={INHERIT} className="min-h-11 md:min-h-0">First active dev workflow (auto)</SelectItem>
          {active.map((w) => (
            <SelectItem key={w.meta.id} value={w.meta.id} className="min-h-11 md:min-h-0">
              <WorkflowTypeIcon type={types.get(w.meta.type)} />{w.meta.name}
            </SelectItem>
          ))}
          {stale && <SelectItem value={value} className="min-h-11 md:min-h-0">{value} (inactive)</SelectItem>}
        </SelectContent>
      </Select>
    </SettingRow>
  )
}

function PauseRow({ repo }: { repo: string }) {
  const qc = useQueryClient()
  const f = useFieldIds()
  const runtime = useQuery({ queryKey: qk.runtime(repo), queryFn: () => api.getRuntime(repo), staleTime: 10_000 })
  const state = runtime.data?.state
  const paused = state === 'paused'
  const toggle = useMutation({
    mutationFn: () => (paused ? api.resumeRuntime(repo) : api.pauseRuntime(repo)),
    onSuccess: (status) => {
      qc.setQueryData(qk.runtime(repo), status)
      void qc.invalidateQueries({ queryKey: qk.repos })
    },
    onError: (e: Error) => toast.error(paused ? 'Could not resume' : 'Could not pause', { description: e.message }),
  })
  const label = !state ? 'Loading…' : paused ? 'Paused: new runs wait until you resume.' : state === 'external' ? 'Another mifal process runs this repo.' : state === 'stopped' ? 'The engine is not running.' : 'Running: picks up Ready issues.'
  return (
    <SettingRow label="Engine" htmlFor={f.id} descId={f.descId} testId="row-engine" help={<span data-testid="engine-state">{label}</span>}>
      <Button
        id={f.id}
        type="button"
        variant="outline"
        data-testid="settings-pause"
        className="max-md:h-11"
        disabled={!state || state === 'external' || state === 'stopped' || toggle.isPending}
        onClick={() => toggle.mutate()}
      >
        {toggle.isPending ? <LoaderCircleIcon className="animate-spin" /> : paused ? <PlayIcon /> : <PauseIcon />}
        {paused ? 'Resume engine' : 'Pause engine'}
      </Button>
    </SettingRow>
  )
}

function SkillsRow({ repo }: { repo: string }) {
  const f = useFieldIds()
  return (
    <SettingRow label="Skills" htmlFor={f.id} descId={f.descId} testId="row-skills" help="Choose which skills are active in this repo, and in which chat types.">
      <Button id={f.id} variant="outline" data-testid="settings-skills" className="max-md:h-11" render={<Link to={`/skills?repo=${encodeURIComponent(repo)}`} />}>
        <SparklesIcon /> Manage skills
      </Button>
    </SettingRow>
  )
}

function ExplorerRow({ repo }: { repo: string }) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const f = useFieldIds()
  const run = useMutation({
    mutationFn: () => api.explore(repo),
    onSuccess: (r) => {
      void qc.invalidateQueries({ queryKey: qk.workflows(repo) })
      void qc.invalidateQueries({ queryKey: qk.runsAll(repo) })
      void qc.invalidateQueries({ queryKey: qk.repos })
      toast.success('Exploring the repo', { description: 'The draft workflow appears when the run finishes.' })
      navigate(repoPath(repo, `/runs/explore/${r.seq}`))
    },
    onError: (e: Error) => toast.error('Could not start the explorer', { description: e.message }),
  })
  return (
    <SettingRow label="Explorer" htmlFor={f.id} descId={f.descId} testId="row-explorer" help="Runs the explorer agent (real Claude run, ~$0.30) to detect test and lint commands, write context and draft a workflow.">
      <Button id={f.id} type="button" variant="outline" data-testid="settings-explore" className="max-md:h-11" disabled={run.isPending} onClick={() => run.mutate()}>
        {run.isPending ? <LoaderCircleIcon className="animate-spin" /> : <CompassIcon />} Run explorer
      </Button>
    </SettingRow>
  )
}

function DangerRow({ title, text, children, testId }: { title: string; text: string; children: React.ReactNode; testId: string }) {
  return (
    <div data-testid={testId} className="flex flex-col gap-3 px-4 py-4 sm:px-5 md:flex-row md:items-center">
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium">{title}</p>
        <p className="mt-0.5 text-xs leading-relaxed text-muted-foreground">{text}</p>
      </div>
      {children}
    </div>
  )
}

function Danger({ repo, onRemove }: { repo: RepoSummary; onRemove: () => void }) {
  const relocate = useRelocateRepoDialog((s) => s.open)
  return (
    <SectionCard id="danger" title="Danger zone" description="Move this repo or stop managing it.">
      <DangerRow testId="danger-relocate" title="Relocate…" text="The repo moved on disk? Point mifal at the new folder. History and settings are kept.">
        <Button type="button" variant="outline" className="max-md:h-11" data-testid="settings-relocate" onClick={() => relocate(repo.id)}>Relocate…</Button>
      </DangerRow>
      <DangerRow testId="danger-remove" title="Remove from mifal" text="Unregisters the repo. Its files, including the .mifal folder, are kept, so you can add it again later.">
        <Button type="button" variant="destructive" className="max-md:h-11" data-testid="settings-remove" onClick={onRemove}>Remove from mifal</Button>
      </DangerRow>
    </SectionCard>
  )
}

function OverridesForm({ repo, summary, view, onRemove }: { repo: string; summary: RepoSummary; view: RepoSettingsView; onRemove: () => void }) {
  const qc = useQueryClient()
  const global = useQuery({ queryKey: qk.globalSettings, queryFn: api.getGlobalSettings, staleTime: 30_000 })
  const [values, setValues] = useState<FormValues>(() => toRepoForm(view.overrides))
  const [seen, setSeen] = useState(view)
  const [showErrors, setShowErrors] = useState(false)
  const [active, pick] = useScrollSpy(SECTIONS)
  useHashScroll(SECTIONS, pick)

  if (seen !== view) {
    setSeen(view)
    if (!isDirty(values, toRepoForm(seen.overrides))) setValues(toRepoForm(view.overrides))
  }
  const base = toRepoForm(view.overrides)
  const dirty = isDirty(values, base)
  const allErrors = validateRepo(values)
  const errors = Object.fromEntries(Object.entries(allErrors).filter(([k]) => showErrors || (values[k] ?? '') !== (base[k] ?? '')))
  const errorCount = Object.keys(allErrors).length
  const set = (k: string, v: string) => setValues((f) => ({ ...f, [k]: v }))

  const save = useMutation({
    mutationFn: () => api.saveRepoSettings(repo, fromRepoForm(values, view.overrides)),
    onSuccess: (res) => {
      qc.setQueryData(qk.settings(repo), res)
      setSeen(res)
      setValues(toRepoForm(res.overrides))
      setShowErrors(false)
      void qc.invalidateQueries({ queryKey: qk.runtime(repo) })
      void qc.invalidateQueries({ queryKey: qk.doctor(repo) })
      void qc.invalidateQueries({ queryKey: qk.repos })
      toast.success('Settings saved')
    },
    onError: (e: Error) => toast.error('Could not save settings', { description: e.message }),
  })

  const submit = (e?: React.FormEvent) => {
    e?.preventDefault()
    if (!dirty || save.isPending) return
    if (errorCount > 0) { setShowErrors(true); return }
    save.mutate()
  }

  const inheritedLimits = global.data?.limits ?? view.effective.limits
  const inheritedModel = global.data?.default_model ?? view.effective.default_model
  const globalEffort = global.data ? global.data.default_effort : view.effective.default_effort
  const globalTip = (global.data ? global.data.tip_effort : view.effective.tip_effort) ?? 'off'
  const globalTipModel = (global.data ? global.data.tip_model : view.effective.tip_model) ?? 'off'
  const globalBoost = (global.data ? global.data.planner_boost : view.effective.planner_boost) ?? 'off'
  const effortTipNow = effectiveTip(values.tip_effort, globalTip)  // #1350: one comparison at a time
  const modelTipNow = effectiveTip(values.tip_model, globalTipModel)
  const detected = summary.github

  return (
    <form onSubmit={submit} noValidate className="contents">
      <ManagerAutoWarning levels={{ ...(global.data?.manager.levels ?? view.manager.levels), ...managerFromRepoForm(values).levels }} />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 md:grid-cols-[11rem_minmax(0,1fr)] md:gap-10">
        <SectionNav sections={SECTIONS} active={active} onPick={pick} />
        <div className="grid min-w-0 grid-cols-[minmax(0,1fr)] gap-10">
          <SectionCard id="github" title="GitHub" description={detected ? 'Which GitHub repository mifal watches, and where PRs are opened.' : 'Connect GitHub so mifal can read issues and open PRs.'}>
            {!detected && !values.repo.trim() && (
              <div data-testid="connect-github" className="flex items-start gap-2.5 bg-status-warn/8 px-4 py-3 text-sm sm:px-5">
                <TriangleAlertIcon className="mt-0.5 size-4 shrink-0 text-status-warn-text" aria-hidden />
                <p>This folder has no GitHub remote. Enter the repository below (owner/name) to connect it.</p>
              </div>
            )}
            <TextRow
              name="repo"
              label="Repository"
              testId="settings-repo"
              values={values}
              set={set}
              errors={errors}
              placeholder={detected ?? 'owner/name'}
              help={<>{detected ? <>Detected from the git remote: <span data-testid="detected-repo" className="font-mono text-foreground">{detected}</span>. Set this only to override it.</> : 'Overrides the git remote. Leave empty if there is none.'}</>}
            />
            <TextRow name="base_branch" label="Base branch" testId="settings-base-branch" values={values} set={set} errors={errors} placeholder="default branch" help="Branch that PRs are opened against and worktrees start from. Empty uses the repository’s default branch." />
          </SectionCard>

          <SectionCard id="engine" title="Engine" description="Whether this repo is processing issues, and how much at once.">
            <DefaultWorkflowRow repo={repo} values={values} set={set} />
            <PauseRow repo={repo} />
            <NumRow spec={SPECS.max_concurrent} values={values} set={set} errors={errors} inherit={DEFAULT_REPO_CONCURRENCY} />
            <NumRow spec={SPECS.worktree_keep_days} values={values} set={set} errors={errors} inherit={3} />
            <NumRow spec={SPECS.idle_poll_interval_s} values={values} set={set} errors={errors} inherit={180} />
            <NumRow spec={SPECS.phone_audit_max_routes} values={values} set={set} errors={errors} inherit={6} />
            <NumRow spec={SPECS.phone_audit_timeout_s} values={values} set={set} errors={errors} inherit={240} />
          </SectionCard>

          <SectionCard id="limits" title="Limits & model" description="Leave a field empty to inherit the global default. Set it to override for this repo only.">
            <MoveModelsCard repo={repo} />
            <ModelRow values={values} set={set} errors={errors} inheritLabel={`Inherit (${inheritedModel})`} />
            <EffortRow values={values} set={set} inheritLabel={`Inherit (global: ${globalEffort ?? 'model default'})`} />
            <TipEffortRow values={values} set={set} inheritLabel={`Inherit (global: ${globalTip})`} inheritedValue={globalTip} otherCompare={modelTipNow === 'compare'} />
            <TipModelRow values={values} set={set} inheritLabel={`Inherit (global: ${globalTipModel})`} inheritedValue={globalTipModel} otherCompare={effortTipNow === 'compare'} />
            <PlannerBoostRow values={values} set={set} inheritLabel={`Inherit (global: ${globalBoost})`} inheritedValue={globalBoost} />
            {LIMIT_KEYS.map((k) => <NumRow key={k} spec={SPECS[k]} values={values} set={set} errors={errors} inherit={inheritedLimits[k]} />)}
          </SectionCard>

          <SectionCard id="explorer" title="Explorer" description="Let an agent read the repo and write context and a draft workflow.">
            <ExplorerRow repo={repo} />
          </SectionCard>

          <SectionCard id="skills" title="Skills" description="Where skills are active in this repo.">
            <SkillsRow repo={repo} />
          </SectionCard>

          <SectionCard id="learning" title="Learning" description="What mifal proposes to remember about this repo.">
            <LearnRow values={values} set={set} inheritLabel={`Inherit (${global.data ? (global.data.learn_from_runs ? 'on' : 'off') : 'global'})`} />
          </SectionCard>

          <SectionCard id="umbrellas" title="Umbrellas" description="Issues that group sub-tickets.">
            <StackUmbrellasRow values={values} set={set} />
          </SectionCard>

          <SectionCard id="follow-ups" title="Follow-ups" description="How mifal tidies the Follow-ups list.">
            <FollowUpCleanupRow values={values} set={set} />
          </SectionCard>

          <SectionCard id="labels" title="Labels" description="How mifal treats label edits made on GitHub.">
            <LabelsLockedRow values={values} set={set} />
          </SectionCard>

          <SectionCard id="web-access" title="Web access" description="What the Planner and Coder may read on the web, and what they ask you for.">
            <WebAccessRow values={values} set={set} errors={errors} />
            <WebAskRow values={values} set={set} errors={errors} added={view.overrides.web_access?.added ?? []} />
          </SectionCard>

          <PublishSection repo={repo} values={values} set={set} errors={errors} />

          <SectionCard id="tests" title="Tests" description="What the Run tests step runs on this machine.">
            <LocalTestsRow values={values} set={set} />
            <ReuseAgentTestsRow values={values} set={set} />
            <AnswerFirstRow values={values} set={set} />
          </SectionCard>

          <SectionCard id="security" title="Security" description="What the programs that agents start can reach on this computer.">
            <WallRow values={values} set={set} />
          </SectionCard>

          <SectionCard id="brain" title="Brain" description="Which notes the librarian writes wait for your approval.">
            <BrainApprovalRow values={values} set={set} />
          </SectionCard>

          <ManagerSection scope="repo" values={values} set={set} errors={errors} inherited={global.data?.manager ?? view.manager} />

          <EnvSection repo={repo} values={values} set={set} errors={errors} />

          <MergeSection repo={repo}>
            <TestsInRow values={values} set={set} defaultValue={view.tests_in_default} reason={view.tests_in_reason} />
            <MergeTestsRow values={values} set={set} defaultValue={view.merge_tests_default} reason={view.merge_tests_reason} testsIn={(values.tests_in && values.tests_in !== '__inherit' ? values.tests_in : view.tests_in_default) as 'local' | 'ci'} />
          </MergeSection>
          <SandboxesSection repo={repo} />

          <ProductionSection repo={repo} />

          <DesignProfileSection repo={repo} />

          <DoctorPanel id="health" title="Health" description="What mifal needs to run this repo." queryKey={qk.doctor(repo)} queryFn={() => api.getDoctor(repo)} />

          <Danger repo={summary} onRemove={onRemove} />
        </div>
      </div>
      <SaveBar dirty={dirty} errorCount={errorCount} saving={save.isPending} onDiscard={() => { setValues(base); setShowErrors(false) }} />
    </form>
  )
}

function MissingRepo({ repo, onRemove }: { repo: RepoSummary; onRemove: () => void }) {
  const relocate = useRelocateRepoDialog((s) => s.open)
  return (
    <div data-testid="repo-missing" className="rounded-2xl border border-dashed bg-card p-6 text-center">
      <Badge variant="destructive" className="mb-3 h-6 px-2.5">{repo.state === 'not_git' ? 'Not a git repo' : 'Missing'}</Badge>
      <p className="mx-auto max-w-md text-sm text-muted-foreground">{repo.state_detail ?? 'The folder is gone, so settings are unavailable.'} Relocate it, or remove it from mifal.</p>
      <div className="mt-5 flex flex-wrap justify-center gap-2">
        <Button variant="outline" className="max-md:h-11" onClick={() => relocate(repo.id)}>Relocate…</Button>
        <Button variant="destructive" className="max-md:h-11" onClick={onRemove}>Remove from mifal</Button>
      </div>
    </div>
  )
}

export default function RepoSettingsPage() {
  usePageTitle(['Settings', useOptionalRepoId()])
  const repoId = useRepoId()
  const navigate = useNavigate()
  const repos = useRepos()
  const summary = repos.data?.repos.find((r) => r.id === repoId)
  const usable = summary?.state === 'ok'
  const view = useQuery({ queryKey: qk.settings(repoId), queryFn: () => api.getRepoSettings(repoId), enabled: usable })
  const [removing, setRemoving] = useState(false)

  let body: React.ReactNode
  if (repos.isPending) body = <FormSkeleton sections={6} />
  else if (repos.isError) body = <LoadError title="Couldn’t load this repo" error={repos.error as Error} onRetry={() => void repos.refetch()} retrying={repos.isFetching} />
  else if (!summary) {
    body = (
      <div role="alert" data-testid="repo-unknown" className="rounded-2xl border bg-card px-6 py-14 text-center">
        <h2 className="text-base font-semibold">Repo not found</h2>
        <p className="mt-1 text-sm text-muted-foreground">There is no repo with the id “{repoId}”.</p>
        <Link to="/" className="mt-4 inline-block text-sm font-medium underline underline-offset-2">Back to all repos</Link>
      </div>
    )
  } else if (!usable) body = <MissingRepo repo={summary} onRemove={() => setRemoving(true)} />
  else if (view.isPending) body = <FormSkeleton sections={6} />
  else if (view.isError) body = <LoadError title="Couldn’t load settings" error={view.error as Error} onRetry={() => void view.refetch()} retrying={view.isFetching} />
  else body = <OverridesForm key={repoId} repo={repoId} summary={summary} view={view.data} onRemove={() => setRemoving(true)} />

  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto max-w-5xl px-4 py-8 sm:px-6 sm:py-10">
        {summary ? <RepoHeader repo={summary} /> : <PageHeader title="Repo settings" />}
        {body}
      </main>
      <RemoveRepoDialog repo={removing ? (summary ?? null) : null} onClose={() => setRemoving(false)} onRemoved={() => navigate('/')} />
    </div>
  )
}
