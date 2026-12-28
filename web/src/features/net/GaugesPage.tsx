import { useState } from 'react'
import { Link } from 'react-router'
import { AlertTriangleIcon, CheckCircle2Icon, HammerIcon, Loader2Icon, PauseCircleIcon, PlayIcon, ShieldCheckIcon, TargetIcon } from 'lucide-react'
import { SiteHeader } from '@/components/site-header'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError, PageHeader } from '@/features/settings/layout'
import { usePageTitle } from '@/hooks/use-page-title'
import type { GaugeName, NetLoopState, NetView } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { CheckFolders } from './CheckFolders'
import { Gauge, GAUGE_NAMES } from './Gauge'
import { GaugeHistory } from './GaugeHistory'
import { useNetLoop, useNets, usePauseNet, useResumeNet } from './hooks'
import { NetDialog } from './NetDialog'
import { pickNet, viewOf, type GaugesView } from './gaugesView'
import { NetNav } from './NetNav'
import { ProgramResults } from './ProgramResults'

/** The gauges in plain words: this page is meant to be shown to people who do not know the words of the factory. */
const PLAIN: Record<GaugeName, { label: string; hint: string }> = {
  surface: { label: 'Things it does', hint: 'Routes, commands and pages that a test proves' },
  reach: { label: 'Code the tests run', hint: 'Share of the code that the tests actually run' },
  mutation: { label: 'Mistakes the tests catch', hint: 'Share of small deliberate mistakes that make a test fail' },
}
const LABELS: Record<GaugeName, string> = { surface: PLAIN.surface.label, reach: PLAIN.reach.label, mutation: PLAIN.mutation.label }

interface Banner { icon: React.ReactNode; title: string; tone: string }
const icon = (c: React.ReactNode) => <span className="mt-0.5 grid size-7 shrink-0 place-items-center rounded-full bg-background/70" aria-hidden>{c}</span>

function banner(view: GaugesView, loop: NetLoopState, closed: boolean): Banner {
  const active = 'border-status-active/30 bg-status-active/5'
  const warn = 'border-status-warn/40 bg-status-warn/5'
  if (closed && !['targets_met', 'plateau', 'budget'].includes(loop.stop.state)) {
    return { icon: icon(<PauseCircleIcon className="size-4" />), title: 'Closed', tone: warn }
  }
  switch (view) {
    case 'building': return { icon: icon(<HammerIcon className="size-4" />), title: 'Building the test harness', tone: active }
    case 'first-round': return { icon: icon(<Loader2Icon className="size-4 animate-spin motion-reduce:animate-none" />), title: loop.measuring ? 'Measuring the first round' : 'The first round is about to start', tone: active }
    case 'running': return { icon: icon(<Loader2Icon className="size-4 animate-spin motion-reduce:animate-none" />), title: loop.measuring ? 'Measuring round ' + (loop.rounds.length + 1) : 'Working on the missing tests', tone: active }
    case 'waiting': return {
      icon: icon(<PauseCircleIcon className="size-4" />), tone: warn,
      title: loop.paused_reason === 'user' ? 'Paused by you' : loop.paused_reason === 'usage_limit' ? 'Waiting for the Claude limit' : 'Waiting for a free slot',
    }
    case 'cannot-measure': return { icon: icon(<AlertTriangleIcon className="size-4" />), title: 'Cannot measure yet', tone: warn }
    default: return loop.stop.state === 'targets_met'
      ? { icon: icon(<CheckCircle2Icon className="size-4" />), title: 'Done: every target is met', tone: 'border-status-ok/40 bg-status-ok/5' }
      : { icon: icon(loop.stop.state === 'budget' ? <AlertTriangleIcon className="size-4" /> : <TargetIcon className="size-4" />), tone: warn,
          title: loop.stop.state === 'budget' ? 'Stopped: the budget is used' : 'Stopped: nothing new in the last rounds' }
  }
}

function StatusBanner({ view, loop, closed }: { view: GaugesView; loop: NetLoopState; closed: boolean }) {
  const b = banner(view, loop, closed)
  const why = view === 'done' ? '' : loop.stop.reason
  const next = closed ? (b.title === 'Closed' ? 'This safety net was closed. Build a new one to start again.' : '') : loop.next_step
  return (
    <div role="status" aria-live="polite" data-testid="gauges-status" data-view={view} className={cn('flex items-start gap-3 rounded-2xl border p-4', b.tone)}>
      {b.icon}
      <div className="min-w-0">
        <h2 className="text-base font-semibold">{b.title}</h2>
        {why && <p className="mt-0.5 text-sm text-muted-foreground" data-testid="gauges-why">{why}</p>}
        {next && <p className="mt-0.5 text-sm text-muted-foreground" data-testid="gauges-next">{closed ? next : <><span className="font-medium text-foreground">Next:</span> {next}</>}</p>}
      </div>
    </div>
  )
}

function Missing({ loop, view }: { loop: NetLoopState; view: GaugesView }) {
  const items = view === 'done' && loop.stop.state !== 'targets_met' ? [...loop.missing, ...loop.uncovered.slice(0, 5).map((u) => u.replace(/^[a-z_]+:/, '').replace(/\s*\((missing|weak|covered)\)$/, ''))] : loop.missing
  if (items.length === 0) return null
  return (
    <section aria-labelledby="missing-title" className="rounded-2xl border bg-card p-4 sm:p-5" data-testid="gauges-missing">
      <h2 id="missing-title" className="text-sm font-semibold">What is still missing</h2>
      <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-muted-foreground">{items.map((m) => <li key={m}>{m}</li>)}</ul>
    </section>
  )
}

function Findings({ loop, net }: { loop: NetLoopState; net: NetView }) {
  const repo = useRepoId()
  const bugs = loop.bugs.slice(-3).reverse()
  const dead = loop.dead_code.filter((d) => d.status === 'waiting').slice(-3).reverse()
  if (bugs.length === 0 && dead.length === 0) return null
  return (
    <section aria-labelledby="findings-title" className="rounded-2xl border bg-card p-4 sm:p-5" data-testid="gauges-findings">
      <h2 id="findings-title" className="text-sm font-semibold">Latest findings</h2>
      <ul className="mt-2 grid gap-2 text-sm">
        {bugs.map((b) => <li key={b.id} className="break-words"><span className="font-medium">Looks wrong:</span> <span className="text-muted-foreground">{b.observed || b.why}</span></li>)}
        {dead.map((d) => <li key={d.id} className="break-words"><span className="font-medium">May be unused:</span> <span className="text-muted-foreground">{d.file}{d.reason ? `: ${d.reason}` : ''}</span></li>)}
      </ul>
      <Link to={repoPath(repo, `/net/${net.issue}/findings`)} className="mt-2 inline-flex min-h-11 items-center text-sm text-primary underline-offset-4 hover:underline md:min-h-8">See all findings</Link>
    </section>
  )
}

function Controls({ net, loop, view }: { net: NetView; loop: NetLoopState; view: GaugesView }) {
  const pause = usePauseNet(net.issue)
  const resume = useResumeNet(net.issue)
  if (net.state !== 'approved' || view === 'done') return null
  const stopped = loop.user_paused || view === 'cannot-measure'
  return stopped ? (
    <Button className="max-md:h-11" data-testid="gauges-resume" disabled={resume.isPending} onClick={() => resume.mutate()}><PlayIcon /> {view === 'cannot-measure' ? 'Try again' : 'Go on'}</Button>
  ) : (
    <Button variant="outline" className="max-md:h-11" data-testid="gauges-pause" disabled={pause.isPending} onClick={() => pause.mutate()}><PauseCircleIcon /> Pause</Button>
  )
}

/** A net that runs or has finished: three gauges, their history, what is missing, the findings and the programs. */
export function NetGauges({ net }: { net: NetView }) {
  const repo = useRepoId()
  const { data: loop, error, refetch, isFetching } = useNetLoop(net.issue, true, net.state === 'closed')
  if (error) return <LoadError title="Could not load the gauges" error={error} onRetry={() => void refetch()} retrying={isFetching} testId="gauges-error" />
  if (!loop) return <Skeleton className="h-64 w-full rounded-2xl" data-testid="gauges-loading" />
  const view = viewOf(net, loop)
  const targets = net.survey?.targets ?? { surface: 100, reach: 90, mutation: 80 }
  const last = loop.rounds.at(-1)
  return (
    <div className="grid gap-4" data-testid="gauges" data-view={view}>
      <StatusBanner view={view} loop={loop} closed={net.state === 'closed'} />
      <div className="flex flex-wrap items-center gap-2">
        <Controls net={net} loop={loop} view={view} />
        <Button variant="ghost" className="max-md:h-11" nativeButton={false} render={<Link to={repoPath(repo, `/net/${net.issue}`)} />} data-testid="gauges-details">All the details</Button>
      </div>
      <section aria-label="The three gauges" className="grid gap-3 sm:grid-cols-3" data-testid="gauges-three">
        {GAUGE_NAMES.map((g) => (
          <Gauge key={g} name={g} label={PLAIN[g].label} hint={PLAIN[g].hint} value={loop.gauges[g]} target={targets[g]} delta={last?.delta[g]} unavailable={loop.unavailable[g]} />
        ))}
      </section>
      <GaugeHistory rounds={loop.rounds} labels={LABELS} />
      <Missing loop={loop} view={view} />
      <ProgramResults programs={loop.programs} measuredOn={loop.measured_on} />
      <Findings loop={loop} net={net} />
      {view !== 'done' && net.state === 'approved' && <CheckFolders key={(net.check_folders ?? []).join(',')} issue={net.issue} folders={net.check_folders ?? []} />}
    </div>
  )
}

/** No net yet: what a net is and the button to build one. */
function NoNet() {
  const [open, setOpen] = useState(false)
  return (
    <section className="rounded-2xl border bg-card p-5 sm:p-6" data-testid="gauges-none" data-view="none">
      <div className="flex items-start gap-3">
        <ShieldCheckIcon className="mt-0.5 size-5 shrink-0 text-muted-foreground" aria-hidden />
        <div className="min-w-0">
          <h2 className="text-base font-semibold">No safety net yet</h2>
          <p className="mt-1 text-sm text-muted-foreground">
            A safety net is a set of tests that use the program the way a person does, and pin down what it does today. With it, a change that breaks something is caught before it merges.
          </p>
          <p className="mt-2 text-sm text-muted-foreground">Once it is built, this page shows three gauges: how much of what the program does is tested, how much of its code the tests run, and how many deliberate mistakes the tests catch.</p>
          <Button className="mt-4 max-md:h-11" data-testid="gauges-build" onClick={() => setOpen(true)}><ShieldCheckIcon /> Build safety net</Button>
        </div>
      </div>
      <NetDialog open={open} onClose={() => setOpen(false)} />
    </section>
  )
}

function GettingReady({ net }: { net: NetView }) {
  const repo = useRepoId()
  const text = net.state === 'surveying' ? 'mifal is reading the repo to see what the net has to cover.'
    : net.state === 'ready' ? 'The survey is done and waits for your approval.' : 'The survey failed. Open it to try again.'
  return (
    <section className="rounded-2xl border bg-card p-5 sm:p-6" data-testid="gauges-getting-ready" data-view="getting-ready">
      <h2 className="text-base font-semibold">{net.state === 'surveying' ? 'Getting ready' : net.state === 'ready' ? 'Waiting for your approval' : 'The survey failed'}</h2>
      <p className="mt-1 text-sm text-muted-foreground">{text} The gauges appear after the first round.</p>
      <Button className="mt-4 max-md:h-11" nativeButton={false} render={<Link to={repoPath(repo, `/net/${net.issue}`)} />} data-testid="gauges-open-survey">
        {net.state === 'ready' ? 'Review and approve' : 'Open the survey'}
      </Button>
    </section>
  )
}

/** `/r/:repo/net/gauges`: the gauges of the safety net, for people who work on the repo and for people who are shown it. */
export default function GaugesPage() {
  usePageTitle(['Safety net'])
  const { data: nets, error, refetch, isFetching } = useNets()
  const net = pickNet(nets)
  return (
    <div className="min-h-dvh" data-screen="coverage-gauges-page">
      <SiteHeader />
      <main className="mx-auto max-w-3xl px-4 py-8 sm:px-6 sm:py-10">
        <NetNav issue={net?.issue} />
        <PageHeader title="Safety net" description="How well the tests protect this repo, and what is left to do." />
        {error ? <LoadError title="Could not load the safety net" error={error} onRetry={() => void refetch()} retrying={isFetching} testId="gauges-error" />
          : !nets ? <Skeleton className="h-64 w-full rounded-2xl" data-testid="gauges-loading" />
          : !net ? <NoNet />
          : net.state === 'approved' || net.state === 'closed' ? <NetGauges net={net} />
          : <GettingReady net={net} />}
      </main>
    </div>
  )
}
