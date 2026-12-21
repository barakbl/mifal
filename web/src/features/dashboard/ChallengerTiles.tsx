import { formatK } from '@/features/runs/lib/context'
import type { ChallengerOwn, ChallengerPeriod } from '@/lib/api/types'

export const pct = (v: number | null | undefined, digits = 0): string => (v == null ? '—' : `${(v * 100).toFixed(digits)}%`)
const money = (v: number): string => `$${v.toFixed(2)}`

/** Change in points between two shares, or null when either period has no number. */
export function pointsChange(cur: number | null, prev: number | null): number | null {
  return cur == null || prev == null ? null : Math.round((cur - prev) * 100)
}

export function Tile({ label, value, note, testid }: { label: string; value: string; note?: string; testid: string }) {
  return (
    <div data-testid={testid} className="flex min-w-0 flex-col gap-0.5 rounded-lg border bg-background px-3 py-2.5">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="text-xl font-semibold tabular-nums">{value}</dd>
      {note && <dd className="text-xs text-muted-foreground">{note}</dd>}
    </div>
  )
}

const signed = (n: number | null, unit: string): string | undefined => (n == null ? undefined : `${n > 0 ? '+' : ''}${n} ${unit} vs the period before`)

/** The four tiles under the chart: rework share, cost per merged ticket, brain weight, runs needing help (the clean pass rate is the lead number). */
export function NumberTiles({ cur, prev }: { cur: ChallengerPeriod; prev: ChallengerPeriod }) {
  // the brain's size is stored in bytes; four bytes are about one token (an estimate, like the context panel's)
  const tokens = cur.brain.mean_bytes_per_prompt == null ? null : Math.round(cur.brain.mean_bytes_per_prompt / 4)
  const helped = cur.needed_help_share == null ? null : Math.round(cur.needed_help_share * cur.runs)
  const before = prev.state === 'ok' ? prev : null
  return (
    <dl className="grid grid-cols-2 gap-2.5 max-[340px]:grid-cols-1 md:grid-cols-4" data-testid="challenger-tiles">
      <Tile testid="tile-rework" label="Rework share" value={pct(cur.rework_share)} note={signed(pointsChange(cur.rework_share, before?.rework_share ?? null), 'pts')} />
      <Tile
        testid="tile-cost" label="Cost per merged ticket" value={cur.cost_per_ticket_usd == null ? '—' : money(cur.cost_per_ticket_usd)}
        note={before?.cost_per_ticket_usd != null && cur.cost_per_ticket_usd != null ? `${money(before.cost_per_ticket_usd)} the period before` : undefined}
      />
      <Tile
        testid="tile-brain" label="Brain weight" value={tokens == null ? '—' : `${formatK(tokens)} tokens a run`}
        note={cur.brain.notes != null ? `${cur.brain.notes} notes${cur.brain.reasoned_share != null ? ` · ${pct(cur.brain.reasoned_share)} chosen for a reason` : ''}` : undefined}
      />
      <Tile
        testid="tile-help" label="Runs needing help" value={helped == null ? '—' : String(helped)}
        note={cur.needed_help_share == null ? undefined : `${pct(cur.needed_help_share, 1)} of ${cur.runs} runs`}
      />
    </dl>
  )
}

/** The Challenger's own record. The two gains are two boxes, never one total: measured is solid, estimated is dashed. */
export function OwnNumbers({ own }: { own: ChallengerOwn }) {
  const hit = own.hit_rate
  return (
    <div className="flex flex-col gap-3" data-testid="challenger-own">
      <dl className="grid grid-cols-2 gap-2.5 max-[340px]:grid-cols-1 md:grid-cols-5">
        <Tile testid="own-opened" label="Opened" value={String(own.opened)} />
        <Tile testid="own-proven" label="Proven" value={String(own.proven)} />
        <Tile testid="own-not-proven" label="Not proven" value={String(own.not_proven)} />
        <Tile testid="own-accepted" label="Accepted" value={String(own.accepted)} />
        <Tile testid="own-dismissed" label="Dismissed" value={String(own.dismissed)} />
        <Tile testid="own-done" label="Done by itself" value={String(own.own_actions)} />
        <Tile testid="own-undone" label="Undone" value={String(own.undone)} />
        <Tile
          testid="own-hit" label="Hit rate" value={hit.n === 0 ? '—' : hit.few ? `${hit.k} of ${hit.n}` : pct(hit.rate)}
          note={hit.n === 0 ? 'no change settled yet' : hit.few ? 'too few to call a rate' : `${hit.k} of ${hit.n} worked`}
        />
        <Tile testid="own-oldest" label="Oldest waiting" value={own.oldest_waiting_days == null ? '—' : `${own.oldest_waiting_days} ${own.oldest_waiting_days === 1 ? 'day' : 'days'}`} />
      </dl>
      <div className="grid gap-2.5 sm:grid-cols-2" data-testid="own-gains">
        <div data-testid="gain-measured" className="flex flex-col gap-0.5 rounded-lg border-2 border-foreground bg-foreground px-3 py-2.5 text-background">
          <span className="text-xs opacity-80">Gains measured</span>
          <span className="text-xl font-semibold tabular-nums">${Math.round(own.gains.measured_usd_week)} a week</span>
          <span className="text-xs opacity-80">from runs after a change</span>
        </div>
        <div data-testid="gain-estimated" className="flex flex-col gap-0.5 rounded-lg border-2 border-dashed border-muted-foreground/60 px-3 py-2.5">
          <span className="text-xs text-muted-foreground">Gains estimated</span>
          <span className="text-xl font-semibold tabular-nums">≈ ${Math.round(own.gains.estimated_usd_week)} a week</span>
          <span className="text-xs text-muted-foreground">not measured yet · never added to measured</span>
        </div>
      </div>
    </div>
  )
}
