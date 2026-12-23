import type { DashPlannerComparison, DashPlannerGroup } from '@/lib/api/types'
import { formatCost, formatDuration } from '@/lib/format-run'
import { PanelShell } from './PanelShell'
import { plannerVerdict } from './plannerVerdict'

const pct = (v: number | null) => (v == null ? '–' : `${Math.round(v * 100)}%`)
const num = (v: number | null) => (v == null ? '–' : String(Math.round(v * 10) / 10))
const time = (v: number | null) => (v == null ? '–' : formatDuration(v))
const pair = (mean: number | null, median: number | null) => (mean == null || median == null ? '–' : `${formatCost(mean)} · ${formatCost(median)}`)

function Metric({ label, value, testid }: { label: string; value: string; testid: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3 py-1">
      <dt className="min-w-0 text-xs text-muted-foreground">{label}</dt>
      <dd className="shrink-0 text-sm font-medium tabular-nums" data-testid={testid}>{value}</dd>
    </div>
  )
}

function Metrics({ g, prefix }: { g: DashPlannerGroup; prefix: string }) {
  const id = (k: string) => `${prefix}-${g.key}-${k}`
  return (
    <dl className="mt-1 divide-y">
      <Metric label="One Coder round" value={pct(g.one_round_share)} testid={id('one-round')} />
      <Metric label="Coder rounds (mean)" value={num(g.avg_coder_rounds)} testid={id('rounds')} />
      <Metric label="Failed or cancelled" value={pct(g.failed_share)} testid={id('failed')} />
      <Metric label="Planner cost (mean · median)" value={pair(g.avg_planner_cost_usd, g.median_planner_cost_usd)} testid={id('planner-cost')} />
      <Metric label="Rework cost (mean · median)" value={pair(g.avg_rework_cost_usd, g.median_rework_cost_usd)} testid={id('rework-cost')} />
      <Metric label="Run cost (mean · median)" value={pair(g.avg_run_cost_usd, g.median_run_cost_usd)} testid={id('run-cost')} />
      <Metric label="Run time (median)" value={time(g.median_run_ms)} testid={id('run-time')} />
      <Metric label="Drift from the plan (median)" value={pct(g.median_drift)} testid={id('drift')} />
      <Metric label="Runs with more than 25% drift" value={pct(g.drift_over_share)} testid={id('drift-over')} />
    </dl>
  )
}

function GroupCard({ g }: { g: DashPlannerGroup }) {
  return (
    <section data-testid={`planner-group-${g.key}`} aria-label={g.label} className="min-w-0 rounded-lg border bg-background/40 p-3">
      <h3 className="text-sm font-medium">
        {g.label} <span className="text-muted-foreground">· {g.runs} {g.runs === 1 ? 'run' : 'runs'}</span>
      </h3>
      {!g.enough && <p className="mt-1 text-xs text-muted-foreground" data-testid={`planner-few-${g.key}`}>not enough runs yet</p>}
      {g.runs > 0 && <Metrics g={g} prefix="planner" />}
      {g.runs > 0 && <p className="mt-1 text-xs text-muted-foreground" data-testid={`planner-drift-runs-${g.key}`}>Drift known for {g.drift_runs} of {g.runs} {g.runs === 1 ? 'run' : 'runs'}</p>}
    </section>
  )
}

/** "Planner comparison" (#1382): the stronger Planner against the one that stays, on rework, cost and drift from the plan. Counted by code. */
export function PlannerComparison({ comparison }: { comparison: DashPlannerComparison }) {
  const empty = comparison.groups.length === 0
  return (
    <PanelShell
      testid="planner-comparison-panel"
      title="Planner comparison"
      hint="Does a stronger Planner (Opus at high effort) pay for itself in less rework? Counted from the finished runs of the Stronger Planner setting, no model involved."
    >
      {empty ? (
        <p className="text-sm text-muted-foreground" data-testid="planner-empty">
          No finished run with a stronger Planner record in this period yet. Set “Stronger Planner” to Compare in Settings to start measuring.
          {comparison.own_excluded > 0 && ` ${comparison.own_excluded} ${comparison.own_excluded === 1 ? 'run was' : 'runs were'} left out: the Planner already ran on Opus or at high effort.`}
        </p>
      ) : (
        <div className="space-y-3">
          <p className="text-sm" data-testid="planner-verdict">{plannerVerdict(comparison)}</p>
          <div className="grid min-w-0 gap-3 md:grid-cols-2">
            {comparison.groups.map((g) => <GroupCard key={g.key} g={g} />)}
          </div>
          {comparison.sizes.length > 0 && (
            <details className="min-w-0 rounded-lg border" data-testid="planner-sizes">
              <summary className="flex min-h-11 cursor-pointer items-center px-3 text-sm font-medium outline-none focus-visible:ring-3 focus-visible:ring-ring/50 md:min-h-9">
                Split by the size of the first diff
              </summary>
              <div className="space-y-3 border-t p-3">
                <p className="text-xs text-muted-foreground">Code files in the first Coder step’s diff. Not split by the hard or easy tip: the Planner writes that tip, so a stronger Planner may move tickets between the groups.</p>
                {comparison.sizes.map((s) => (
                  <section key={s.key} data-testid={`planner-size-${s.key}`} aria-label={`${s.key} code files`} className="min-w-0">
                    <h3 className="text-sm font-medium">{s.key} code files</h3>
                    <div className="mt-1 grid min-w-0 gap-3 md:grid-cols-2">
                      {s.groups.map((g) => (
                        <div key={g.key} data-testid={`planner-size-${s.key}-${g.key}`} className="min-w-0 rounded-lg border bg-background/40 p-3">
                          <h4 className="text-sm font-medium">{g.label} <span className="text-muted-foreground">· {g.runs} {g.runs === 1 ? 'run' : 'runs'}</span></h4>
                          {!g.enough && <p className="mt-1 text-xs text-muted-foreground">not enough runs yet</p>}
                          {g.runs > 0 && <Metrics g={g} prefix={`planner-size-${s.key}`} />}
                        </div>
                      ))}
                    </div>
                  </section>
                ))}
              </div>
            </details>
          )}
          {comparison.own_excluded > 0 && (
            <p className="text-xs text-muted-foreground" data-testid="planner-excluded">
              {comparison.own_excluded} {comparison.own_excluded === 1 ? 'run' : 'runs'} left out: the Planner already ran on Opus or at high effort.
            </p>
          )}
        </div>
      )}
    </PanelShell>
  )
}
