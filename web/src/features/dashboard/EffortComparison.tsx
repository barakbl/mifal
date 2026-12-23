import { Hint } from '@/components/hint'
import type { DashEffortComparison, DashEffortGroup } from '@/lib/api/types'
import { formatCost, formatDuration } from '@/lib/format-run'
import { friendlyModel } from '@/lib/models'
import { PanelShell } from './PanelShell'

const pct = (v: number | null) => (v == null ? '–' : `${Math.round(v * 100)}%`)
const num = (v: number | null) => (v == null ? '–' : String(Math.round(v * 10) / 10))
const money = (v: number | null) => (v == null ? '–' : formatCost(v))
const time = (v: number | null) => (v == null ? '–' : formatDuration(v))

/** The verdict between the two hard groups: counted by code, never a model's opinion. */
export function verdictText(c: DashEffortComparison): string {
  if (c.difference === 'more_than_chance') {
    const points = c.difference_points ?? 0
    return `The one-round share on high is ${Math.abs(points)} points ${points >= 0 ? 'higher' : 'lower'} than on medium: more than chance.`
  }
  if (c.difference === 'could_be_chance') return 'The one-round share differs between high and medium, but it could be chance.'
  return 'Not enough runs yet to say whether high helps (20 runs in each hard group).'
}

function Metric({ label, value, testid }: { label: string; value: string; testid: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3 py-1">
      <dt className="min-w-0 text-xs text-muted-foreground">{label}</dt>
      <dd className="shrink-0 text-sm font-medium tabular-nums" data-testid={testid}>{value}</dd>
    </div>
  )
}

function GroupCard({ g }: { g: DashEffortGroup }) {
  return (
    <section data-testid={`effort-group-${g.key}`} aria-label={g.label} className="min-w-0 rounded-lg border bg-background/40 p-3">
      <h3 className="text-sm font-medium">
        {g.label} <span className="text-muted-foreground">· {g.runs} {g.runs === 1 ? 'run' : 'runs'}</span>
      </h3>
      {g.default_effort_runs > 0 && (
        <p className="text-xs text-muted-foreground" data-testid={`effort-default-${g.key}`}>
          <Hint text="Older runs with no recorded effort count as medium: the effort Claude Code used by default.">default effort</Hint>: {g.default_effort_runs} of {g.runs}
        </p>
      )}
      {!g.enough && <p className="mt-1 text-xs text-muted-foreground" data-testid={`effort-few-${g.key}`}>not enough runs yet</p>}
      {g.runs > 0 && (
        <dl className="mt-1 divide-y">
          <Metric label="One Coder round" value={pct(g.one_round_share)} testid={`effort-${g.key}-one-round`} />
          <Metric label="Coder rounds (mean)" value={num(g.avg_coder_rounds)} testid={`effort-${g.key}-rounds`} />
          <Metric label="Coder cost (median)" value={money(g.median_coder_cost_usd)} testid={`effort-${g.key}-coder-cost`} />
          <Metric label="Run cost (median)" value={money(g.median_run_cost_usd)} testid={`effort-${g.key}-run-cost`} />
          <Metric label="Coder time (median)" value={time(g.median_coder_ms)} testid={`effort-${g.key}-coder-time`} />
          <Metric label="Run time (median)" value={time(g.median_run_ms)} testid={`effort-${g.key}-run-time`} />
          <Metric label="Failed or cancelled" value={pct(g.failed_share)} testid={`effort-${g.key}-failed`} />
        </dl>
      )}
    </section>
  )
}

const modelText = (m: string | null | undefined) => (m ? friendlyModel(m) : 'runs that did not record a model')

function Body({ comparison }: { comparison: DashEffortComparison }) {
  return (
    <div className="space-y-3">
      <p className="text-sm" data-testid="effort-verdict">{verdictText(comparison)}</p>
      <div className="grid min-w-0 gap-3 md:grid-cols-3">
        {comparison.groups.map((g) => <GroupCard key={g.key} g={g} />)}
      </div>
      {comparison.owner_excluded > 0 && (
        <p className="text-xs text-muted-foreground" data-testid="effort-excluded">
          {comparison.owner_excluded} {comparison.owner_excluded === 1 ? 'run' : 'runs'} left out: set by hand, or ran at low effort.
        </p>
      )}
    </div>
  )
}

/** "Effort comparison" (#1308): hard tickets on high against hard tickets on medium against easy ones. The numbers belong to
 *  one Coder model; runs on another model are counted apart (#1349). */
export function EffortComparison({ comparison }: { comparison: DashEffortComparison }) {
  const empty = comparison.groups.length === 0
  const others = (comparison.other_models ?? []).filter((o) => o.groups.length > 0)
  return (
    <PanelShell
      testid="effort-comparison-panel"
      title="Effort comparison"
      hint="Does high effort help on the tickets the Planner calls hard? Counted from the finished runs with a tip, no model involved."
    >
      {empty ? (
        <p className="text-sm text-muted-foreground" data-testid="effort-empty">
          No finished run with a Planner tip in this period yet. Turn on “Use the Planner’s effort tip” (Compare) in Settings to start measuring.
        </p>
      ) : (
        <div className="space-y-3">
          {(comparison.model || others.length > 0) && (
            <p className="text-xs text-muted-foreground" data-testid="effort-model">Numbers for the Coder on {modelText(comparison.model)}. Other models are counted apart.</p>
          )}
          <Body comparison={comparison} />
          {others.map((o) => (
            <details key={o.model ?? 'none'} data-testid="effort-other-model" className="rounded-lg border bg-background/40 p-3">
              <summary className="cursor-pointer text-sm font-medium">Coder on {modelText(o.model)}</summary>
              <div className="mt-3"><Body comparison={o} /></div>
            </details>
          ))}
        </div>
      )}
    </PanelShell>
  )
}
