import type { NetLoopState, NetView } from '@/lib/api/types'

export type GaugesView = 'none' | 'getting-ready' | 'building' | 'first-round' | 'running' | 'waiting' | 'done' | 'cannot-measure'

/** Which of the page's states a net is in (the page and its tests share it). */
export function viewOf(net: NetView | undefined, loop: NetLoopState | undefined): GaugesView {
  if (!net) return 'none'
  if (net.state === 'surveying' || net.state === 'ready' || net.state === 'failed') return 'getting-ready'
  if (net.state === 'closed') return 'done'  // a closed net is over, whatever its loop said when it was closed
  if (!loop) return 'building'
  switch (loop.stop.state) {
    case 'building_harness': return 'building'
    case 'paused': return 'waiting'
    case 'targets_met': case 'plateau': case 'budget': return 'done'
    case 'cannot_measure': return 'cannot-measure'
    default: return loop.rounds.length === 0 ? 'first-round' : 'running'
  }
}

/** The net the page shows: the one that runs, else the newest closed one. */
export function pickNet(nets: NetView[] | undefined): NetView | undefined {
  if (!nets) return undefined
  return nets.find((n) => n.state !== 'failed' && n.state !== 'closed') ?? [...nets].reverse().find((n) => n.state === 'closed' && n.survey)
}

