import { Hint } from '@/components/hint'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowDownIcon, ArrowUpIcon, ExternalLinkIcon, PencilIcon, PlusIcon, Trash2Icon } from 'lucide-react'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { RepoStatusDot } from '@/components/repo-status'
import { SiteHeader } from '@/components/site-header'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { useAddRepoDialog } from '@/features/repos/AddRepoDialog'
import { GithubMark } from '@/features/repos/GithubMark'
import { tildify } from '@/features/repos/lib'
import { useRelocateRepoDialog } from '@/features/repos/RelocateRepoDialog'
import { RemoveRepoDialog } from '@/features/repos/RemoveRepoDialog'
import { RenameRepoDialog } from '@/features/repos/RenameRepoDialog'
import { api, qk } from '@/lib/api/client'
import type { GlobalSettings, RepoList, RepoSummary } from '@/lib/api/types'
import { repoPath, useRepos } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { ChatSection } from './ChatSection'
import { DoctorPanel } from './DoctorPanel'
import {
  fromGlobalForm, isDirty, LIMIT_KEYS, SPECS, toGlobalForm, validateGlobal, type FormValues,
} from './forms'
import { FormSkeleton, LoadError, PageHeader, SaveBar, SectionCard, SectionNav, useScrollSpy } from './layout'
import { ChallengerSection } from './ChallengerSection'
import { TipEffortRow } from './TipEffortRow'
import { TipModelRow } from './TipModelRow'
import { PlannerBoostRow } from './PlannerBoostRow'
import { EffortRow, LearnRow, MergeManagerRow, ModelRow, NumRow, PauseDeploysRow, SelfUpdateRow, TextRow } from './rows'
import { ManagerAutoWarning } from './ManagerAutoWarning'
import { ManagerSection } from './ManagerSection'
import { managerFromGlobalForm } from './managerForm'
import { NotificationsSection } from './NotificationsSection'
import { WorkflowTypesSection } from './WorkflowTypesSection'
import { usePageTitle } from '@/hooks/use-page-title'

const SECTIONS = [
  { id: 'repos', label: 'Repos' },
  { id: 'types', label: 'Workflow types' },
  { id: 'defaults', label: 'Defaults' },
  { id: 'manager', label: 'Board manager' },
  { id: 'challenger', label: 'Challenger' },
  { id: 'notifications', label: 'Notifications' },
  { id: 'chat', label: 'Chat' },
  { id: 'health', label: 'Machine health' },
] as const

function StateBadge({ repo }: { repo: RepoSummary }) {
  if (repo.state === 'ok') {
    const s = repo.runtime?.state
    const label = !repo.runtime ? 'Engine off' : s === 'paused' ? 'Paused' : s === 'external' ? 'Observer' : repo.runtime.needs_setup.length ? 'Setup needed' : 'Running'
    return <Badge variant="secondary" className="h-5" data-testid="repo-state">{label}</Badge>
  }
  return <Badge variant="destructive" className="h-5" data-testid="repo-state">{repo.state === 'not_git' ? 'Not a git repo' : 'Missing'}</Badge>
}

function RepoRow({ repo, index, count, busy, onMove, onRename, onRemove }: {
  repo: RepoSummary; index: number; count: number; busy: boolean
  onMove: (index: number, dir: -1 | 1) => void
  onRename: (r: RepoSummary) => void
  onRemove: (r: RepoSummary) => void
}) {
  const relocate = useRelocateRepoDialog((s) => s.open)
  const icon = 'max-md:size-11 md:size-8'
  return (
    <li data-testid="repo-row" data-repo={repo.id} className="flex flex-col gap-3 px-4 py-3.5 sm:px-5 md:flex-row md:items-center">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <RepoStatusDot repo={repo} />
          {repo.state === 'ok' ? (
            <Link to={repoPath(repo.id)} className="rounded-sm text-sm font-medium outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50 touch-target-inline">{repo.name}</Link>
          ) : (
            <span className="text-sm font-medium text-muted-foreground">{repo.name}</span>
          )}
          <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-[11px] text-muted-foreground">{repo.id}</code>
          <StateBadge repo={repo} />
        </div>
        <div className="mt-1 flex min-w-0 flex-wrap items-center gap-x-3 gap-y-0.5 text-xs text-muted-foreground">
          <Hint text={repo.path}><span className="truncate font-mono">{tildify(repo.path)}</span></Hint>
          {repo.github && <span className="inline-flex items-center gap-1"><GithubMark className="size-3" />{repo.github}</span>}
        </div>
      </div>
      <div className="flex shrink-0 items-center gap-0.5 max-md:-mx-1.5">
        <Button type="button" variant="ghost" size="icon" className={icon} aria-label={`Move ${repo.name} up`} disabled={busy || index === 0} onClick={() => onMove(index, -1)}><ArrowUpIcon /></Button>
        <Button type="button" variant="ghost" size="icon" className={icon} aria-label={`Move ${repo.name} down`} disabled={busy || index === count - 1} onClick={() => onMove(index, 1)}><ArrowDownIcon /></Button>
        <Button type="button" variant="ghost" size="icon" className={icon} aria-label={`Rename ${repo.name}`} onClick={() => onRename(repo)}><PencilIcon /></Button>
        {repo.state !== 'ok' ? (
          <Button type="button" variant="ghost" size="sm" className="max-md:h-11" onClick={() => relocate(repo.id)}>Relocate…</Button>
        ) : (
          <Link to={repoPath(repo.id, '/settings')} aria-label={`${repo.name} settings`} className={cn('inline-grid place-items-center rounded-lg text-sm outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50', icon)}><ExternalLinkIcon className="size-4" /></Link>
        )}
        <Button type="button" variant="ghost" size="icon" className={cn(icon, 'text-destructive hover:text-destructive')} aria-label={`Remove ${repo.name}`} onClick={() => onRemove(repo)}><Trash2Icon /></Button>
      </div>
    </li>
  )
}

function ReposSection({ onRename, onRemove }: { onRename: (r: RepoSummary) => void; onRemove: (r: RepoSummary) => void }) {
  const q = useRepos()
  const qc = useQueryClient()
  const openAdd = useAddRepoDialog((s) => s.open)
  const repos = q.data?.repos ?? []
  const move = useMutation({
    mutationFn: ({ index, dir }: { index: number; dir: -1 | 1 }) => api.updateRepo(repos[index].id, { position: index + dir }) /* the target index in the list */,
    onMutate: ({ index, dir }) => {
      qc.setQueryData<RepoList>(qk.repos, (old) => {
        if (!old) return old
        const list = [...old.repos]
        ;[list[index], list[index + dir]] = [list[index + dir], list[index]]
        return { ...old, repos: list }
      })
    },
    onError: (e: Error) => toast.error('Could not reorder', { description: e.message }),
    onSettled: () => { void qc.invalidateQueries({ queryKey: qk.repos }) },
  })
  return (
    <SectionCard
      id="repos"
      title="Repos"
      description="The repos mifal manages, in the order they appear in the switcher."
      action={<Button type="button" size="sm" className="max-md:h-11" data-testid="settings-add-repo" onClick={openAdd}><PlusIcon /> Add repo</Button>}
    >
      {q.isPending ? (
        <div className="space-y-3 p-4" aria-busy="true" aria-label="Loading repos">{[0, 1].map((i) => <Skeleton key={i} className="h-11" />)}</div>
      ) : q.isError ? (
        <p role="alert" className="p-4 text-sm text-destructive">Couldn’t load repos: {(q.error as Error).message}</p>
      ) : repos.length === 0 ? (
        <p data-testid="repos-empty" className="p-5 text-sm text-muted-foreground">No repos yet. Add one to get started.</p>
      ) : (
        <ul aria-label="Repos" className="divide-y">
          {repos.map((r, i) => (
            <RepoRow key={r.id} repo={r} index={i} count={repos.length} busy={move.isPending} onMove={(index, dir) => move.mutate({ index, dir })} onRename={onRename} onRemove={onRemove} />
          ))}
        </ul>
      )}
    </SectionCard>
  )
}

function DefaultsForm({ data, children }: { data: GlobalSettings; children?: React.ReactNode }) {
  const qc = useQueryClient()
  const [values, setValues] = useState<FormValues>(() => toGlobalForm(data))
  const [seen, setSeen] = useState(data)
  const [showErrors, setShowErrors] = useState(false)
  const [active, pick] = useScrollSpy(SECTIONS)

  if (seen !== data) {
    setSeen(data)
    if (!isDirty(values, toGlobalForm(seen))) setValues(toGlobalForm(data))
  }
  const base = toGlobalForm(data)
  const dirty = isDirty(values, base)
  const allErrors = validateGlobal(values)
  const errors = Object.fromEntries(Object.entries(allErrors).filter(([k]) => showErrors || (values[k] ?? '') !== (base[k] ?? '')))
  const errorCount = Object.keys(allErrors).length
  const set = (k: string, v: string) => setValues((f) => ({ ...f, [k]: v }))
  // the env override is process-wide, so any open repo's runtime reports it
  const pollOverride = useRepos().data?.repos.find((r) => r.runtime?.poll_interval_override_s != null)?.runtime?.poll_interval_override_s ?? null

  const save = useMutation({
    mutationFn: (body: GlobalSettings) => api.saveGlobalSettings(body),
    onSuccess: (res) => {
      qc.setQueryData(qk.globalSettings, res)
      void qc.invalidateQueries({ queryKey: qk.repos })
      void qc.invalidateQueries({ queryKey: qk.chatStatus })
      setSeen(res)
      setValues(toGlobalForm(res))
      setShowErrors(false)
      toast.success('Settings saved', { description: res.host !== data.host || res.port !== data.port ? 'Restart mifal for the new host or port to apply.' : undefined })
    },
    onError: (e: Error) => toast.error('Could not save settings', { description: e.message }),
  })

  const submit = (e?: React.FormEvent) => {
    e?.preventDefault()
    if (!dirty || save.isPending) return
    if (errorCount > 0) { setShowErrors(true); return }
    save.mutate(fromGlobalForm(values, data))
  }

  return (
    <form onSubmit={submit} noValidate className="contents">
      <ManagerAutoWarning levels={managerFromGlobalForm(values, data.manager).levels} />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 md:grid-cols-[11rem_minmax(0,1fr)] md:gap-10">
        <SectionNav sections={SECTIONS} active={active} onPick={pick} />
        <div className="grid min-w-0 grid-cols-[minmax(0,1fr)] gap-10">
          {children}
          <WorkflowTypesSection />
          <SectionCard id="defaults" title="Defaults" description="Every repo inherits these unless it overrides them in its own settings.">
            <NumRow
              spec={SPECS.poll_interval_s}
              values={values}
              set={set}
              errors={errors}
              extraHelp={pollOverride != null && (
                <span data-testid="poll-override-note" className="mt-1 block">
                  Overridden: the server polls every {pollOverride}s because <code className="font-mono">MIFAL_POLL_INTERVAL_S</code> is set.
                </span>
              )}
            />
            <NumRow spec={SPECS.max_concurrent_total} values={values} set={set} errors={errors} />
            <NumRow spec={SPECS.max_concurrent_checks} values={values} set={set} errors={errors} />
            <NumRow spec={SPECS.baseline_timeout_min} values={values} set={set} errors={errors} />
            <ModelRow values={values} set={set} errors={errors} />
            <EffortRow values={values} set={set} />
            <TipEffortRow values={values} set={set} otherCompare={values.tip_model === 'compare'} />
            <TipModelRow values={values} set={set} otherCompare={values.tip_effort === 'compare'} />
            <PlannerBoostRow values={values} set={set} />
            <LearnRow values={values} set={set} />
            <MergeManagerRow values={values} set={set} />
            <PauseDeploysRow values={values} set={set} />
            <SelfUpdateRow values={values} set={set} />
            {LIMIT_KEYS.map((k) => <NumRow key={k} spec={SPECS[k]} values={values} set={set} errors={errors} />)}
            <TextRow
              name="node_name" label="Node name" testId="settings-node-name" values={values} set={set} errors={errors}
              placeholder="barakbl-laptop"
              help="Set a name when several mifal nodes work on the same repo. A node takes a task by labelling its GitHub issue mifal:node:<name>, so no other node takes it. Empty = a single node."
            />
            <TextRow
              name="auto_take_authors" label="Auto-take authors" testId="settings-auto-take" values={values} set={set} errors={errors}
              placeholder="your-github-login, you@example.com"
              help="With a node name set, this node takes Ready tasks by itself only when their author is listed (GitHub login or email, comma separated), while it has room under the repo's max running. Other tasks are only taken when moved by hand."
            />
            <TextRow
              name="lab_pdf_dir" label="Lab PDF folder" testId="settings-lab-pdf-dir" values={values} set={set} errors={errors}
              placeholder=".mifal/experiments"
              help="Where mifal lab pdf writes. Empty means .mifal/experiments in the repo's folder, which git never sees; files outside .mifal can be committed. A relative path counts from the repo's folder."
            />
            <TextRow name="host" label="Host" testId="settings-host" values={values} set={set} errors={errors} help="Address mifal serve listens on. Applies after a restart." />
            <TextRow name="port" label="Port" testId="settings-port" values={values} set={set} errors={errors} help="Port mifal serve listens on. Applies after a restart." />
          </SectionCard>
          <ManagerSection scope="global" values={values} set={set} errors={errors} />
          <ChallengerSection values={values} set={set} errors={errors} />
          <NotificationsSection />
          <ChatSection values={values} set={set} />
          <DoctorPanel id="health" title="Machine health" description="What mifal needs on this machine, whatever the repo." queryKey={qk.machineDoctor} queryFn={api.getMachineDoctor} />
        </div>
      </div>
      <SaveBar dirty={dirty} errorCount={errorCount} saving={save.isPending} onDiscard={() => { setValues(base); setShowErrors(false) }} />
    </form>
  )
}

export default function GlobalSettingsPage() {
  usePageTitle(['Settings'])
  const settings = useQuery({ queryKey: qk.globalSettings, queryFn: api.getGlobalSettings })
  const [renaming, setRenaming] = useState<RepoSummary | null>(null)
  const [removing, setRemoving] = useState<RepoSummary | null>(null)

  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto max-w-5xl px-4 py-8 sm:px-6 sm:py-10">
        <PageHeader title="Settings" description="Your repos, and the defaults they all inherit." />
        {settings.isPending ? (
          <FormSkeleton sections={4} />
        ) : settings.isError ? (
          <div className="grid gap-10">
            <ReposSection onRename={setRenaming} onRemove={setRemoving} />
            <WorkflowTypesSection />
            <LoadError title="Couldn’t load settings" error={settings.error as Error} onRetry={() => void settings.refetch()} retrying={settings.isFetching} />
          </div>
        ) : (
          <DefaultsForm data={settings.data}>
            <ReposSection onRename={setRenaming} onRemove={setRemoving} />
          </DefaultsForm>
        )}
      </main>
      <RenameRepoDialog repo={renaming} onClose={() => setRenaming(null)} />
      <RemoveRepoDialog repo={removing} onClose={() => setRemoving(null)} />
    </div>
  )
}
