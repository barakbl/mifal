import { Link } from 'react-router'
import { AlertTriangleIcon, CheckCircle2Icon, HammerIcon, Loader2Icon, MapIcon, PauseCircleIcon, TargetIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError } from '@/features/settings/layout'
import type { LoopStatus, NetLoopState, NetView } from '@/lib/api/types'
import { formatCost } from '@/lib/format-run'
import { repoPath, useOptionalRepoId, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { FinalReport } from './FinalReport'
import { Gauge, GAUGE_NAMES } from './Gauge'
import { useNetLoop } from './hooks'
import { ChildList, RoundsTable } from './NetRounds'

export const TERMINAL: LoopStatus[] = ['targets_met', 'plateau', 'budget']

interface Tone { icon: React.ReactNode; title: string; tone: string }
const TONES: Record<LoopStatus, Tone> = {
  building_harness: { icon: <HammerIcon className="size-4" />, title: 'Building the harness', tone: 'border-status-active/30 bg-status-active/5' },
  running: { icon: <Loader2Icon className="size-4 animate-spin motion-reduce:animate-none" />, title: 'Round running', tone: 'border-status-active/30 bg-status-active/5' },
  paused: { icon: <PauseCircleIcon className="size-4" />, title: 'Paused', tone: 'border-status-warn/40 bg-status-warn/5' },
  targets_met: { icon: <CheckCircle2Icon className="size-4" />, title: 'Targets met', tone: 'border-status-ok/40 bg-status-ok/5' },
  plateau: { icon: <TargetIcon className="size-4" />, title: 'Stopped on a plateau', tone: 'border-status-warn/40 bg-status-warn/5' },
  budget: { icon: <AlertTriangleIcon className="size-4" />, title: 'Stopped on the budget', tone: 'border-status-warn/40 bg-status-warn/5' },
  cannot_measure: { icon: <AlertTriangleIcon className="size-4" />, title: 'Cannot measure', tone: 'border-status-warn/40 bg-status-warn/5' },
}

const PAUSE_TEXT = {
  queued: 'Other tickets are waiting for a run slot. Normal tickets come first; the net goes on by itself when they are done.',
  usage_limit: 'The Claude usage limit is in effect. The net goes on by itself when it lifts.',
  user: 'You paused the net. Press Go on to continue.',
} as const

const openTickets = (loop: NetLoopState) => loop.children.filter((c) => c.status === 'open' || c.status === 'in_progress').length

function detail(loop: NetLoopState, net: NetView): string {
  const s = loop.stop
  const inFlight = loop.children.filter((c) => c.kind !== 'harness' && (c.status === 'open' || c.status === 'in_progress')).length
  const survey = net.survey
  switch (s.state) {
    case 'building_harness': return s.reason || 'Waiting for the harness ticket to merge. No scenarios are written before it.'
    case 'running': return inFlight > 0 ? `${inFlight} ticket${inFlight === 1 ? '' : 's'} in flight in round ${loop.rounds.length + 1}.` : 'Measuring and filing the next tickets.'
    case 'paused': return loop.paused_reason ? PAUSE_TEXT[loop.paused_reason] : s.reason
    case 'targets_met': return 'All the gauges that can be measured reached their targets.'
    case 'plateau': return `Less than 1% gain for ${survey?.plateau_rounds ?? 'several'} rounds in a row. ${s.reason}`.trim()
    case 'cannot_measure': return s.reason || 'No gauge could be measured. Each gauge below says why.'
    case 'budget': return `Spent ${formatCost(loop.spent_usd)} of the ${formatCost(survey?.budget_usd)} budget. ${s.reason}`.trim()
  }
}

export function StopBanner({ loop, net }: { loop: NetLoopState; net: NetView }) {
  const repo = useOptionalRepoId()
  if (net.state === 'closed' && !TERMINAL.includes(loop.stop.state)) {
    // closed before it finished: nothing runs any more, so no spinner, no tickets in flight, no Go on
    return (
      <div role="status" aria-live="polite" data-testid="net-state-closed" data-reason="closed" className="flex items-start gap-3 rounded-2xl border border-status-warn/40 bg-status-warn/5 p-4">
        <span className="mt-0.5 grid size-7 shrink-0 place-items-center rounded-full bg-background/70" aria-hidden><PauseCircleIcon className="size-4" /></span>
        <div className="min-w-0">
          <h2 className="text-base font-semibold">Closed</h2>
          <p className="mt-0.5 text-sm text-muted-foreground">This safety net was closed before it finished. Build a new one to start again.</p>
        </div>
      </div>
    )
  }
  const t = TONES[loop.stop.state]
  const state = loop.stop.state === 'paused' && loop.paused_reason ? `paused-${loop.paused_reason}` : loop.stop.state
  return (
    <div role="status" aria-live="polite" data-testid={`net-state-${loop.stop.state}`} data-reason={state} className={cn('flex items-start gap-3 rounded-2xl border p-4', t.tone)}>
      <span className="mt-0.5 grid size-7 shrink-0 place-items-center rounded-full bg-background/70" aria-hidden>{t.icon}</span>
      <div className="min-w-0">
        <h2 className="text-base font-semibold">{t.title}{loop.stop.state === 'paused' && loop.paused_reason === 'usage_limit' && ' · usage limit'}</h2>
        <p className="mt-0.5 text-sm text-muted-foreground">{detail(loop, net)}</p>
        {loop.stop.state === 'paused' && (
          <p className="mt-1 text-sm text-muted-foreground" data-testid="net-paused-more">
            {openTickets(loop)} open ticket{openTickets(loop) === 1 ? '' : 's'} of this net.{' '}
            {repo && <Link className="font-medium text-foreground underline underline-offset-4 touch-target-inline" to={repoPath(repo, '')} data-testid="net-paused-board">See the board</Link>}
          </p>
        )}
      </div>
    </div>
  )
}

/** The program page of an approved net: stop state, gauges, rounds, child tickets, and the final report (R8 to R13, R29, R31, R32). */
export function NetProgram({ net }: { net: NetView }) {
  const repo = useRepoId()
  const { data: loop, error, refetch, isFetching } = useNetLoop(net.issue, true, net.state === 'closed')
  if (error) return <LoadError title="Could not load the net's progress" error={error} onRetry={() => void refetch()} retrying={isFetching} testId="net-error" />
  if (!loop) return <Skeleton className="h-64 w-full rounded-2xl" data-testid="net-loading" />
  const targets = net.survey?.targets ?? { surface: 100, reach: 90, mutation: 80 }
  const last = loop.rounds.at(-1)
  const done = TERMINAL.includes(loop.stop.state)
  return (
    <div className="grid gap-4" data-testid="net-program" data-state={loop.stop.state}>
      <p className="text-sm text-muted-foreground" data-testid="net-scope">
        {net.scope === 'repo' ? 'Whole repo' : net.scope === 'paths' ? net.paths.join(', ') : `Area ${net.area}`}
        {net.state === 'closed' && ' · closed'}
      </p>
      <StopBanner loop={loop} net={net} />
      <div className="grid gap-3 sm:grid-cols-3" data-testid="net-gauges">
        {GAUGE_NAMES.map((g) => <Gauge key={g} name={g} value={loop.gauges[g]} target={targets[g]} delta={last?.delta[g]} unavailable={loop.unavailable[g]} />)}
      </div>
      {done && <FinalReport net={net} loop={loop} />}
      <section className="rounded-2xl border bg-card p-4 sm:p-5" data-testid="net-rounds">
        <h2 className="mb-3 text-sm font-semibold">Rounds</h2>
        <RoundsTable loop={loop} budget={net.survey?.budget_usd ?? 0} plateau={net.survey?.plateau_rounds ?? 2} />
      </section>
      <section className="rounded-2xl border bg-card p-4 sm:p-5" data-testid="net-children">
        <h2 className="mb-3 text-sm font-semibold">Tickets · {loop.children.length}</h2>
        <ChildList items={loop.children} />
      </section>
      <div>
        <Button variant="outline" className="max-md:h-11" nativeButton={false} data-testid="net-open-surface" render={<Link to={repoPath(repo, `/net/${net.issue}/surface`)} />}>
          <MapIcon /> Surface map
        </Button>
      </div>
    </div>
  )
}
