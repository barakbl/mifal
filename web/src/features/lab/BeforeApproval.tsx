import { Link } from 'react-router'
import type { LabBefore } from '@/lib/api/types'
import { formatCost } from '@/lib/format-run'
import { repoPath } from '@/lib/repo'
import { estimateLine } from './lib'

/**
 * What the owner should know before a draft goes to approval, in one place (#1462, d7): what it costs, how likely it finds a real
 * difference of the chosen size, how many Trials this repo counted with the false results to expect, and an earlier experiment with the
 * same blocks. Every word and number comes from the server: the page works out nothing.
 */
export function BeforeApproval({ repo, before }: { repo: string; before: LabBefore }) {
  const est = before.estimate
  return (
    <section aria-labelledby="before-title" data-testid="lab-before" className="mt-3 grid gap-3 rounded-lg border bg-muted/50 p-4">
      <h4 id="before-title" className="font-semibold">Before you send it for approval</h4>
      <dl className="grid gap-3">
        <Fact title="What it costs" testId="before-cost">
          {est ? `${estimateLine(est)}.` : 'No estimate yet.'} It may spend at most {formatCost(before.budget_usd)}.
          {est && est.usd != null ? <span className="block text-sm text-muted-foreground [overflow-wrap:anywhere]">{est.text}</span> : null}
        </Fact>
        <Fact title="Chance of finding a real difference of this size" testId="before-power">{before.power_text}</Fact>
        <Fact title="Trials in this repo so far" testId="before-trials">{before.trials_text}</Fact>
        <Fact title="Tested before" testId="before-earlier">
          {before.earlier
            ? <>{before.earlier.text} <Link className="inline-flex items-center font-medium underline underline-offset-4 max-md:min-h-11 pointer-coarse:min-h-11" to={repoPath(repo, `/lab/${before.earlier.id}`)}>Open experiment {before.earlier.id}</Link></>
            : 'No earlier experiment has the same blocks.'}
        </Fact>
      </dl>
    </section>
  )
}

function Fact({ title, testId, children }: { title: string; testId: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-sm text-muted-foreground">{title}</dt>
      <dd data-testid={testId} className="[overflow-wrap:anywhere]">{children}</dd>
    </div>
  )
}
