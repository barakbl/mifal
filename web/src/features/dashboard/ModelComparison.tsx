import type { DashModelComparison, DashModelGroup } from '@/lib/api/types'
import { formatCost, formatDuration } from '@/lib/format-run'
import { PanelShell } from './PanelShell'

const pct = (v: number | null) => (v == null ? '–' : `${Math.round(v * 100)}%`)
const num = (v: number | null) => (v == null ? '–' : String(Math.round(v * 10) / 10))
const money = (v: number | null) => (v == null ? '–' : formatCost(v))
const time = (v: number | null) => (v == null ? '–' : formatDuration(v))

function Metric({ label, value, testid }: { label: string; value: string; testid: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3 py-1">
      <dt className="min-w-0 text-xs text-muted-foreground">{label}</dt>
      <dd className="shrink-0 text-sm font-medium tabular-nums" data-testid={testid}>{value}</dd>
    </div>
  )
}

function GroupCard({ g }: { g: DashModelGroup }) {
  return (
    <section data-testid={`model-group-${g.key}`} aria-label={g.label} className="min-w-0 rounded-lg border bg-background/40 p-3">
      <h3 className="text-sm font-medium">
        {g.label} <span className="text-muted-foreground">· {g.runs} {g.runs === 1 ? 'run' : 'runs'}</span>
      </h3>
      {!g.enough && <p className="mt-1 text-xs text-muted-foreground" data-testid={`model-few-${g.key}`}>too few runs to tell</p>}
      {g.runs > 0 && (
        <dl className="mt-1 divide-y">
          <Metric label="One Coder round" value={pct(g.one_round_share)} testid={`model-${g.key}-one-round`} />
          <Metric label="Coder rounds (mean)" value={num(g.avg_coder_rounds)} testid={`model-${g.key}-rounds`} />
          <Metric label="Coder cost (median)" value={money(g.median_coder_cost_usd)} testid={`model-${g.key}-coder-cost`} />
          <Metric label="Run cost (median)" value={money(g.median_run_cost_usd)} testid={`model-${g.key}-run-cost`} />
          <Metric label="Run time (median)" value={time(g.median_run_ms)} testid={`model-${g.key}-run-time`} />
        </dl>
      )}
    </section>
  )
}

/** "Model comparison" (#1350): tickets whose tip says Opus, on Opus against stayed on Sonnet. Counted by code. */
export function ModelComparison({ comparison }: { comparison: DashModelComparison }) {
  const empty = comparison.groups.length === 0
  return (
    <PanelShell
      testid="model-comparison-panel"
      title="Model comparison"
      hint="Does Opus save Coder rounds on the tickets whose tip says Opus? Counted from the finished runs of the Compare setting, no model involved."
    >
      {empty ? (
        <p className="text-sm text-muted-foreground" data-testid="model-empty">
          No finished run with a model tip in this period yet. Set “Use the Planner’s model tip” to Compare in Settings to start measuring.
        </p>
      ) : (
        <div className="space-y-3">
          {!comparison.enough && <p className="text-sm" data-testid="model-verdict">Too few runs to tell: at least 10 runs in each group are needed.</p>}
          <div className="grid min-w-0 gap-3 md:grid-cols-2">
            {comparison.groups.map((g) => <GroupCard key={g.key} g={g} />)}
          </div>
          {comparison.owner_excluded > 0 && (
            <p className="text-xs text-muted-foreground" data-testid="model-excluded">
              {comparison.owner_excluded} {comparison.owner_excluded === 1 ? 'run' : 'runs'} left out: the ticket had its own model or effort.
            </p>
          )}
        </div>
      )}
    </PanelShell>
  )
}
