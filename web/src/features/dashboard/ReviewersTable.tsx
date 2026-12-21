import { Hint } from '@/components/hint'
import { ChallengeThis } from '@/features/challenger/ChallengeThis'
import type { DashReviewer } from '@/lib/api/types'
import { formatCost } from '@/lib/format-run'
import { cn } from '@/lib/utils'
import { PanelEmpty, PanelShell } from './PanelShell'

interface Props {
  reviewers: DashReviewer[]
}

const pct = (v: number | null) => (v == null ? '–' : `${Math.round(v * 100)}%`)

const head = 'px-3 py-2 text-right text-xs font-medium whitespace-nowrap text-muted-foreground'
const cell = 'px-3 py-2.5 text-right tabular-nums whitespace-nowrap'
/** The first column stays put while the rest scrolls sideways on a phone. */
const sticky = 'sticky left-0 z-10 bg-card'

/** "Reviewers": what each reviewer costs and how many of its findings were acted on, for the dashboard's filters. */
export function ReviewersTable({ reviewers }: Props) {
  return (
    <PanelShell
      testid="reviewers-panel"
      title="Reviewers"
      hint="What each reviewer costs and how much of what it raised was acted on (fixed, or turned into a ticket)."
    >
      {reviewers.length === 0 ? (
        <PanelEmpty testid="reviewers-empty">No review sessions in this window.</PanelEmpty>
      ) : (
        <div data-testid="reviewers-scroll" role="region" tabIndex={0} aria-label="Reviewers table, scrolls sideways" className="-mx-3 overflow-x-auto focus-visible:outline-2 focus-visible:outline-ring sm:-mx-4">
          <table data-testid="reviewers-table" className="w-full min-w-[44rem] border-collapse text-sm">
            <caption className="sr-only">Reviewers: cost and accepted findings</caption>
            <thead>
              <tr className="border-b">
                <th scope="col" className={cn(head, sticky, 'text-left')}>Reviewer</th>
                <th scope="col" className={head}>Sessions</th>
                <th scope="col" className={head}>Cost</th>
                <th scope="col" className={head}><Hint text={"Blocking / should fix / nice to have"}>Findings</Hint></th>
                <th scope="col" className={head}><Hint text={"Fixed, plus follow-ups that became a ticket"}>Accepted</Hint></th>
                <th scope="col" className={head}><Hint text={"Accepted of raised"}>Resolution</Hint></th>
                <th scope="col" className={head}><Hint text={"Cost of the reviewer divided by its accepted findings"}>Cost / accepted</Hint></th>
                <th scope="col" className={head}><Hint text={"Share of review rounds in which it asked for changes"}>Asks for changes</Hint></th>
              </tr>
            </thead>
            <tbody>
              {reviewers.map((r) => (
                <tr key={r.node_name} data-testid="reviewer-row" className="border-b last:border-0">
                  <th scope="row" className={cn(cell, sticky, 'max-w-40 text-left font-medium')}>
                    <span className="block truncate" title={r.node_name}>{r.node_name}</span>
                    <ChallengeThis className="mt-1" target={{ subject: `Reviewer ${r.node_name}`, title: 'Challenge this reviewer', suggestion: `Does the reviewer ${r.node_name} earn what it costs?` }} />
                  </th>
                  <td className={cell} data-testid="reviewer-sessions">{r.sessions}</td>
                  <td className={cell} data-testid="reviewer-cost">{formatCost(r.cost_usd)}</td>
                  <td className={cell} data-testid="reviewer-findings">
                    <span className="text-status-fail-text">{r.blocking}</span>
                    <span className="text-muted-foreground"> / </span>
                    <span className="text-status-warn-text">{r.should_fix}</span>
                    <span className="text-muted-foreground"> / </span>
                    <span className="text-muted-foreground">{r.nice_to_have}</span>
                  </td>
                  <td className={cell} data-testid="reviewer-accepted">{r.accepted} of {r.raised}</td>
                  <td className={cell} data-testid="reviewer-resolution">{pct(r.resolution_rate)}</td>
                  <td className={cell} data-testid="reviewer-cost-per">
                    {r.cost_per_accepted == null ? <span className="text-muted-foreground">none accepted</span> : formatCost(r.cost_per_accepted)}
                  </td>
                  <td className={cell} data-testid="reviewer-changes">{pct(r.changes_share)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </PanelShell>
  )
}
