import { Link } from 'react-router'
import { Hint } from '@/components/hint'
import type { DashTipGroup } from '@/lib/api/types'
import { formatCost } from '@/lib/format-run'
import { repoPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { PanelShell } from './PanelShell'

const head = 'px-3 py-2 text-right text-xs font-medium whitespace-nowrap text-muted-foreground'
const cell = 'px-3 py-2 text-right tabular-nums whitespace-nowrap'
const num = (v: number | null) => (v == null ? '–' : String(Math.round(v * 10) / 10))

/** "Model tips" (#827): the Planner's advice for the Coder's model and effort against what ran, grouped, with averages. */
export function ModelTipsTable({ groups }: { groups: DashTipGroup[] }) {
  return (
    <PanelShell
      testid="model-tips-panel"
      title="Model tips"
      hint="The Planner's advice for the Coder's model and effort against what ran, and the runs where you chose the model yourself. The tip only changes the effort, and only when the Use the Planner's effort tip setting is on."
    >
      <div className="space-y-4">
        {groups.map((g) => (
          <section key={g.key} data-testid={`model-tips-group-${g.key}`} aria-label={g.label}>
            <h3 className="text-sm font-medium">
              {g.label} <span className="text-muted-foreground">· {g.count} {g.count === 1 ? 'run' : 'runs'}</span>
            </h3>
            <p className="mb-1 text-xs text-muted-foreground" data-testid="model-tips-avg">
              Average: {num(g.avg_coder_rounds)} Coder rounds · {num(g.avg_ci_failures)} CI failures · {num(g.avg_review_rounds)} review rounds · {g.avg_cost_usd == null ? '–' : formatCost(g.avg_cost_usd)}
            </p>
            <div role="region" tabIndex={0} aria-label={`${g.label}, scrolls sideways`} className="-mx-3 overflow-x-auto focus-visible:outline-2 focus-visible:outline-ring sm:-mx-4" data-testid="model-tips-scroll">
              <table className="w-full min-w-[40rem] border-collapse text-sm">
                <thead>
                  <tr className="border-b">
                    <th scope="col" className={cn(head, 'text-left')}>Run</th>
                    <th scope="col" className={head}>Tip</th>
                    <th scope="col" className={head}>Ran</th>
                    <th scope="col" className={head}>Coder rounds</th>
                    <th scope="col" className={head}>CI failures</th>
                    <th scope="col" className={head}><Hint text="Review rounds that produced a verdict">Review rounds</Hint></th>
                    <th scope="col" className={head}>Cost</th>
                    <th scope="col" className={head}>Outcome</th>
                  </tr>
                </thead>
                <tbody>
                  {g.runs.map((r) => (
                    <tr key={`${r.repo}:${r.ticket}:${r.seq}`} data-testid="model-tips-row" className="border-b last:border-0">
                      <th scope="row" className={cn(cell, 'text-left font-medium')}>
                        <Link className="inline-flex items-center underline-offset-2 hover:underline touch-target" to={repoPath(r.repo, `/runs/${encodeURIComponent(r.ticket)}/${r.seq}`)}>
                          {r.repo_name || r.repo} #{r.ticket}
                        </Link>
                      </th>
                      <td className={cn(cell, 'max-w-64 whitespace-normal')}>
                        <div>{r.owner_change ? `You chose ${r.owner_change}` : r.tip}</div>
                        {r.owner_change && r.tip && <div className="text-xs text-muted-foreground" data-testid="model-tips-followed">{r.followed_tip ? 'Followed the tip' : 'Not the tip'}: {r.tip}</div>}
                        {r.why && <div className="text-xs text-muted-foreground" data-testid="model-tips-why">{r.why}</div>}
                      </td>
                      <td className={cell}>{r.ran ?? <span className="text-muted-foreground">not yet</span>}</td>
                      <td className={cell}>{r.coder_rounds}</td>
                      <td className={cell}>{r.ci_failures}</td>
                      <td className={cell}>{r.review_rounds}</td>
                      <td className={cell}>{formatCost(r.cost_usd)}</td>
                      <td className={cell}>{r.outcome}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        ))}
      </div>
    </PanelShell>
  )
}
