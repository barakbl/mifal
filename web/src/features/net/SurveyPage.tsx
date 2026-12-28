import { useState } from 'react'
import { Link, useParams } from 'react-router'
import { CheckCircle2Icon } from 'lucide-react'
import { SiteHeader } from '@/components/site-header'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { Textarea } from '@/components/ui/textarea'
import { LoadError, PageHeader } from '@/features/settings/layout'
import { usePageTitle } from '@/hooks/use-page-title'
import type { NetTargets, NetView, ServiceStrategy, SurfaceKind, Survey } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { splitFolders } from './CheckFolders'
import { useApproveNet, useCloseNet, useNet, useRetrySurvey } from './hooks'
import { NetNav } from './NetNav'
import { NetProgram } from './NetProgram'

const KIND_LABEL: Record<SurfaceKind, string> = {
  http_route: 'HTTP routes', cli_command: 'CLI commands', web_page: 'Web pages', web_action: 'Web actions',
  tui_key: 'TUI keys', file_or_db_write: 'Files and DB tables written', outside_call: 'Outside calls',
}
const STRATEGY_LABEL: Record<ServiceStrategy, string> = {
  repo_fake_mode: "The repo's own fake mode", record_replay_proxy: 'Record and replay proxy', hand_written_fake: 'Hand-written fake',
}

const num = (s: string, fallback: number) => (s.trim() === '' || Number.isNaN(Number(s)) ? fallback : Number(s))

/** `/r/:repo/net/:issue`: the survey of a net, from surveying to the approval (R4 to R7, R35, R45). */
export default function SurveyPage() {
  const repo = useRepoId()
  const issue = Number(useParams().issue)
  const { data, error, refetch, isFetching } = useNet(issue)
  usePageTitle([`Safety net #${issue}`, repo])
  const running = data?.state === 'approved' || data?.state === 'closed'
  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto max-w-3xl px-4 py-8 sm:px-6 sm:py-10">
        <NetNav issue={issue} />
        <PageHeader
          title={running ? `Safety net #${issue}` : `Survey · safety net #${issue}`}
          description={running ? 'How the net is growing: gauges, rounds and tickets.' : 'What the net would cover, and what it needs. Check it and approve.'}
        >
          {data?.state === 'approved' && <CloseNetButton issue={issue} />}
        </PageHeader>
        {error ? <LoadError title="Could not load the net" error={error} onRetry={() => void refetch()} retrying={isFetching} testId="net-error" />
          : !data ? <Skeleton className="h-64 w-full rounded-2xl" />
          : running ? <NetProgram net={data} />
          : <SurveyBody net={data} />}
      </main>
    </div>
  )
}

function CloseNetButton({ issue }: { issue: number }) {
  const close = useCloseNet(issue)
  return (
    <Button size="sm" variant="outline" className="max-md:h-11" data-testid="survey-close" onClick={() => close.mutate()} disabled={close.isPending}>
      {close.isPending ? 'Closing…' : 'Close net'}
    </Button>
  )
}

function Section({ title, children, testId }: { title: string; children: React.ReactNode; testId?: string }) {
  return (
    <section className="rounded-2xl border bg-card p-4 sm:p-5" data-testid={testId}>
      <h2 className="mb-3 text-sm font-semibold">{title}</h2>
      {children}
    </section>
  )
}

function Hint({ id, children }: { id: string; children: React.ReactNode }) {
  return <span id={id} className="text-xs font-normal text-destructive">{children}</span>
}

function SurveyBody({ net }: { net: NetView }) {
  const repo = useRepoId()
  const retry = useRetrySurvey(net.issue)
  if (net.state === 'surveying') {
    return (
      <div role="status" aria-live="polite" data-testid="survey-surveying" className="grid gap-3">
        <p className="text-sm text-muted-foreground">Surveying the repo: reading the sources, finding the surfaces, the outside services and the languages…</p>
        <Skeleton className="h-24 w-full rounded-2xl" /><Skeleton className="h-40 w-full rounded-2xl" /><Skeleton className="h-24 w-full rounded-2xl" />
      </div>
    )
  }
  if (net.state === 'failed' || !net.survey) {
    return (
      <div role="alert" data-testid="survey-failed" className="rounded-2xl border border-destructive/40 bg-destructive/5 p-5">
        <h2 className="text-base font-semibold">The survey failed</h2>
        <p className="mt-1 text-sm text-muted-foreground">{net.survey?.reason || 'The survey did not finish.'}</p>
        <div className="mt-4 flex flex-wrap gap-2">
          <Button className="max-md:h-11" data-testid="survey-retry" onClick={() => retry.mutate()} disabled={retry.isPending}>{retry.isPending ? 'Retrying…' : 'Retry the survey'}</Button>
          <Button variant="outline" className="max-md:h-11" nativeButton={false} render={<Link to={repoPath(repo, '/net')} />}>Back</Button>
        </div>
        {retry.error && <p role="alert" data-testid="survey-retry-error" className="mt-3 text-sm text-destructive">{retry.error.message}</p>}
      </div>
    )
  }
  return <ReadySurvey net={net} survey={net.survey} />
}

function ReadySurvey({ net, survey }: { net: NetView; survey: Survey }) {
  const repo = useRepoId()
  const approve = useApproveNet(net.issue)
  const [targets, setTargets] = useState<Record<keyof NetTargets, string>>({
    surface: String(survey.targets.surface), reach: String(survey.targets.reach), mutation: String(survey.targets.mutation),
  })
  const [plateau, setPlateau] = useState(String(survey.plateau_rounds))
  const [budget, setBudget] = useState(String(survey.budget_usd))
  const [diffs, setDiffs] = useState(survey.allowed_differences.join('\n'))
  const [folders, setFolders] = useState((net.check_folders ?? []).join(', '))
  const close = useCloseNet(net.issue)
  const done = net.state === 'approved' || net.state === 'closed'
  const unsupported = survey.languages.filter((l) => !l.reach_available || !l.mutation_available)
  const targetBad = (k: keyof NetTargets) => num(targets[k], -1) < 0 || num(targets[k], -1) > 100
  const budgetBad = num(budget, 0) <= 0
  const plateauBad = num(plateau, 0) < 1
  const bad = (['surface', 'reach', 'mutation'] as const).some(targetBad) || budgetBad || plateauBad
  const kinds = Object.entries(survey.counts) as [SurfaceKind, number][]

  return (
    <div className="grid gap-4" data-testid="survey-ready">
      {done && (
        <div role="status" data-testid="survey-approved" className="flex items-start gap-2 rounded-2xl border border-status-ok/40 bg-status-ok/5 p-4 text-sm text-status-ok-text">
          <CheckCircle2Icon className="mt-0.5 size-4" aria-hidden />
          <span className="flex-1">
            {net.state === 'closed' ? 'Closed. ' : 'Approved. '}
            {net.harness_issue ? `The harness ticket is #${net.harness_issue}.` : 'The repo already has a harness; it is reused.'}
            {net.state === 'approved' && ' The net stays open until you close it; only one net runs per repo.'}
          </span>
          {net.state === 'approved' && (
            <Button size="sm" variant="outline" className="max-md:h-11" data-testid="survey-close" onClick={() => close.mutate()} disabled={close.isPending}>
              {close.isPending ? 'Closing…' : 'Close net'}
            </Button>
          )}
        </div>
      )}
      <Section title="Project" testId="survey-project">
        <p className="text-sm">{survey.summary}</p>
        <p className="mt-2 flex flex-wrap gap-2 text-xs">
          {survey.languages.map((l) => (
            <span key={l.language} className="rounded-full border px-2 py-0.5" data-testid={`lang-${l.language}`}>
              {l.language}: reach {l.reach_available ? l.tool : 'not available'}, mutation {l.mutation_available ? 'available' : 'not available'}
            </span>
          ))}
        </p>
        {unsupported.length > 0 && (
          <p className="mt-2 text-sm text-muted-foreground" data-testid="survey-unsupported">
            No coverage adapter for {unsupported.map((l) => l.language).join(', ')}: code reach and mutation score show as not available there. Surface coverage still works.
          </p>
        )}
      </Section>
      <Section title={`Surfaces · ${survey.surfaces.length}`} testId="survey-surfaces">
        <ul className="grid gap-1 text-sm sm:grid-cols-2">
          {kinds.map(([k, n]) => (
            <li key={k} className="flex justify-between rounded-lg bg-muted/40 px-3 py-1.5" data-testid={`kind-${k}`}><span>{KIND_LABEL[k]}</span><span className="font-medium tabular-nums">{n}</span></li>
          ))}
        </ul>
      </Section>
      <Section title="Outside services" testId="survey-services">
        {survey.outside_services.length === 0 ? <p className="text-sm text-muted-foreground">None found.</p> : (
          <ul className="grid gap-1 text-sm">
            {survey.outside_services.map((s) => (
              <li key={s.name} className="flex flex-wrap justify-between gap-x-3 break-all"><span>{s.name}</span><span className="text-muted-foreground">{STRATEGY_LABEL[s.strategy]}</span></li>
            ))}
          </ul>
        )}
      </Section>
      {survey.harness && (
        <Section title="Harness" testId="survey-harness">
          <p className="text-sm"><span className="font-medium">{survey.harness.action === 'build' ? 'Build' : 'Reuse'}</span> · <code className="text-xs">{survey.harness.folder}</code></p>
          <p className="mt-1 text-sm text-muted-foreground">{survey.harness.note}</p>
        </Section>
      )}
      <Section title="Targets and budget" testId="survey-targets">
        <div className="grid gap-3 sm:grid-cols-3">
          {(['surface', 'reach', 'mutation'] as const).map((k) => (
            <label key={k} className="grid gap-1 text-sm font-medium capitalize">{k} %
              <Input inputMode="decimal" data-testid={`target-${k}`} value={targets[k]} disabled={done} className="max-md:h-11"
                aria-invalid={targetBad(k) || undefined} aria-describedby={targetBad(k) ? `target-${k}-hint` : undefined}
                onChange={(e) => setTargets({ ...targets, [k]: e.target.value })} />
              {targetBad(k) && <Hint id={`target-${k}-hint`}>A number from 0 to 100</Hint>}
            </label>
          ))}
          <label className="grid gap-1 text-sm font-medium">Plateau after (rounds under 1% gain)
            <Input inputMode="numeric" data-testid="plateau-rounds" value={plateau} disabled={done} className="max-md:h-11"
              aria-invalid={plateauBad || undefined} aria-describedby={plateauBad ? 'plateau-hint' : undefined} onChange={(e) => setPlateau(e.target.value)} />
            {plateauBad && <Hint id="plateau-hint">A whole number of 1 or more</Hint>}
          </label>
          <label className="grid gap-1 text-sm font-medium">Budget (USD)
            <Input inputMode="decimal" data-testid="budget" value={budget} disabled={done} className="max-md:h-11"
              aria-invalid={budgetBad || undefined} aria-describedby={budgetBad ? 'budget-hint' : undefined} onChange={(e) => setBudget(e.target.value)} />
            {budgetBad && <Hint id="budget-hint">An amount above 0</Hint>}
          </label>
        </div>
        <label className="mt-3 grid gap-1 text-sm font-medium">Allowed differences (one per line)
          <Textarea data-testid="allowed-differences" rows={3} value={diffs} disabled={done} onChange={(e) => setDiffs(e.target.value)} placeholder="timestamps, generated ids" />
        </label>
        <label className="mt-3 grid gap-1 text-sm font-medium">Check new routes in (folders, separated by commas)
          <Input data-testid="check-folders-survey" className="max-md:h-11" value={folders} disabled={done} onChange={(e) => setFolders(e.target.value)} placeholder="the whole repo" aria-describedby="check-folders-survey-hint" />
          <Hint id="check-folders-survey-hint">A change that adds a route in one of these folders needs a test. A second program in its own folder can stay out until it is ready.</Hint>
        </label>
      </Section>
      {!done && (
        <div className="flex flex-wrap gap-2">
          <Button
            className="max-md:h-11" data-testid="survey-approve" disabled={bad || approve.isPending}
            onClick={() => approve.mutate({
              targets: { surface: num(targets.surface, 100), reach: num(targets.reach, 90), mutation: num(targets.mutation, 80) },
              plateau_rounds: num(plateau, 2), budget_usd: num(budget, 50),
              allowed_differences: diffs.split('\n').map((d) => d.trim()).filter(Boolean),
              ...(folders.trim() ? { check_folders: splitFolders(folders) } : {}),
            })}
          >{approve.isPending ? 'Approving…' : 'Approve'}</Button>
          <Button variant="outline" className="max-md:h-11" nativeButton={false} render={<Link to={repoPath(repo, '/net')} />}>Back</Button>
          {approve.error && <p role="alert" data-testid="survey-approve-error" className="basis-full text-sm text-destructive">{approve.error.message}</p>}
        </div>
      )}
    </div>
  )
}
