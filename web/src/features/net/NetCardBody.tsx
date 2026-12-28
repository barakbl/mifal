import { Link } from 'react-router'
import { CheckCircle2Icon, Loader2Icon, PauseCircleIcon, ShieldCheckIcon } from 'lucide-react'
import type { LoopStatus, NetView } from '@/lib/api/types'
import { repoPath, useOptionalRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { GAUGE_NAMES, MiniGauge } from './Gauge'
import { useNetLoop } from './hooks'

const STATE: Record<LoopStatus, { label: string; tone: string }> = {
  building_harness: { label: 'Building the harness', tone: 'text-status-active-text' },
  running: { label: 'Running', tone: 'text-status-active-text' },
  paused: { label: 'Paused', tone: 'text-status-warn-text' },
  targets_met: { label: 'Done · targets met', tone: 'text-status-ok-text' },
  plateau: { label: 'Done · plateau', tone: 'text-status-warn-text' },
  budget: { label: 'Done · budget spent', tone: 'text-status-warn-text' },
  cannot_measure: { label: 'Cannot measure', tone: 'text-status-warn-text' },
}
const PAUSE = { queued: 'waiting for a run slot', usage_limit: 'Claude usage limit', user: 'paused by you' } as const

/** The safety net on its umbrella card: state, the three gauges, the round and the tickets, and a link to the program page. */
export function NetCardBody({ net }: { net: NetView }) {
  const repo = useOptionalRepoId()
  const { data: loop } = useNetLoop(net.issue)
  if (!loop) return <div data-testid={`net-card-${net.issue}`} className="px-3 pb-3 text-xs text-muted-foreground">Safety net…</div>
  const s = STATE[loop.stop.state]
  const targets = net.survey?.targets ?? { surface: 100, reach: 90, mutation: 80 }
  const done = loop.stop.state === 'targets_met' || loop.stop.state === 'plateau' || loop.stop.state === 'budget'
  const open = loop.children.filter((c) => c.status === 'open' || c.status === 'in_progress').length
  const Icon = done ? CheckCircle2Icon : loop.stop.state === 'paused' ? PauseCircleIcon : loop.stop.state === 'running' || loop.stop.state === 'building_harness' ? Loader2Icon : ShieldCheckIcon
  return (
    <div data-testid={`net-card-${net.issue}`} data-state={loop.stop.state} className="grid gap-2 px-3 pb-3">
      <p className={cn('flex items-center gap-1.5 text-xs font-medium', s.tone)} data-testid={`net-card-state-${net.issue}`}>
        <Icon className={cn('size-3.5', loop.stop.state === 'running' && 'animate-spin motion-reduce:animate-none')} aria-hidden />
        {s.label}{loop.stop.state === 'paused' && loop.paused_reason && <span className="font-normal text-muted-foreground"> · {PAUSE[loop.paused_reason]}</span>}
      </p>
      <div className="grid grid-cols-3 gap-2">{GAUGE_NAMES.map((g) => <MiniGauge key={g} name={g} value={loop.gauges[g]} target={targets[g]} />)}</div>
      <p className="flex flex-wrap items-center gap-x-2 text-[11px] text-muted-foreground">
        <span>{loop.rounds.length === 0 ? 'No round yet' : `Round ${loop.rounds.length}`}</span>
        <span>·</span>
        <span>{loop.children.length} ticket{loop.children.length === 1 ? '' : 's'}{!done && open > 0 && `, ${open} open`}</span>
        {repo && <Link to={repoPath(repo, `/net/${net.issue}`)} className="ml-auto inline-flex min-h-8 items-center text-primary underline-offset-4 hover:underline" data-testid={`net-card-link-${net.issue}`}>Open the net</Link>}
      </p>
    </div>
  )
}
