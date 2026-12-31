// The numbers for each lane (#1585): its steps, time, cost, Coder rounds, what its own review found, and what the final review
// found in its files afterwards. One card for each lane, so it reads the same on a phone and on a desktop.
import { Link } from 'react-router'
import type { ResultLane } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { findingsText, laneTime, LANE_PHASES, usd } from './lib'

function Pair({ label, value, id, warn }: { label: string; value: string; id: string; warn?: boolean }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className={`break-words text-sm tabular-nums ${warn ? 'font-medium text-status-warn-text' : ''}`} data-testid={`lane-${id}`}>{value}</dd>
    </div>
  )
}

export function Lanes({ lanes, phase }: { lanes: ResultLane[]; phase: string }) {
  const repo = useRepoId()
  if (lanes.length === 0 || !LANE_PHASES.includes(phase)) return null
  return (
    <section aria-labelledby="umbrella-lanes-h" className="space-y-2" data-testid="umbrella-lanes">
      <h2 id="umbrella-lanes-h" className="text-sm font-semibold">Lanes <span className="font-normal text-muted-foreground">{lanes.length}</span></h2>
      <ul className="grid gap-2 md:grid-cols-2">
        {lanes.map((l) => (
          <li key={l.key} data-testid="umbrella-lane" data-lane={l.key} className="min-w-0 space-y-2 rounded-lg border bg-card px-3 py-2.5">
            <p className="min-w-0 text-sm break-words">
              {l.run_seq != null ? (
                <Link to={repoPath(repo, `/runs/${l.number}/${l.run_seq}`)} className="font-medium underline-offset-2 hover:underline focus-visible:underline">#{l.number}</Link>
              ) : <span className="font-medium">#{l.number}</span>}{' '}
              <span>{l.title}</span>
            </p>
            <dl className="grid grid-cols-2 gap-x-3 gap-y-2 md:grid-cols-3">
              <Pair id="steps" label="Steps" value={String(l.steps)} />
              <Pair id="time" label="Time" value={laneTime(l.duration_ms)} />
              <Pair id="cost" label="Cost" value={usd(l.cost_usd)} />
              <Pair id="rounds" label="Coder rounds" value={String(l.coder_rounds)} />
              <Pair id="review" label="Its own review" value={findingsText(l.review)} />
              <Pair id="final" label="Final review found after" value={findingsText(l.final)} warn={l.final != null && l.final.blocking + l.final.smaller > 0} />
            </dl>
          </li>
        ))}
      </ul>
      <p className="text-xs text-muted-foreground">"Final review found after" is what the lane's own review missed.</p>
    </section>
  )
}
