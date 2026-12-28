import type { ReactNode } from 'react'
import type { LabExperimentDetail } from '@/lib/api/types'
import { cn } from '@/lib/utils'

/** A text that runs in the box, in full: newlines and indentation kept, long lines wrap. Who approves has to be able to read it (#1465). */
function Code({ label, children, side }: { label: string; children: string; side?: 'A' | 'B' }) {
  return (
    <div className="min-w-0" data-testid={side ? `own-command-${side.toLowerCase()}` : 'own-score'}>
      <p className="mb-1 flex items-center gap-2 text-sm text-muted-foreground">
        {side ? (
          <span aria-hidden className={cn('grid size-6 shrink-0 place-items-center rounded-md border border-foreground text-xs font-bold text-foreground', side === 'B' && 'bg-foreground text-background')}>{side}</span>
        ) : null}
        {label}
      </p>
      <pre tabIndex={0} aria-label={label} className="max-h-96 overflow-auto rounded-md border bg-muted/40 p-3 font-mono text-xs leading-relaxed whitespace-pre-wrap break-words [overflow-wrap:anywhere]">{children}</pre>
    </div>
  )
}

const Row = ({ label, children }: { label: string; children: ReactNode }) => (
  <div className="flex flex-wrap gap-x-2"><dt className="text-muted-foreground">{label}</dt><dd className="min-w-0 [overflow-wrap:anywhere]">{children}</dd></div>
)

/** The plan of a bring-your-own test (#1465): command A, command B and the score script in full, then the cases, the unit, the direction,
 *  the time limit and the commit. Shown at the approval and in the Plan step, on a phone too. */
export function OwnPlan({ e }: { e: LabExperimentDetail }) {
  const own = e.own
  const change = e.change
  if (!own || !change) return null
  const cases = Array.isArray(own.cases) ? `${own.cases.length} cases: ${own.cases.join(', ')}` : `${own.cases.repeat} runs of each command`
  return (
    <div data-testid="own-plan" className="grid gap-3">
      <p className="text-sm text-muted-foreground">Both commands run in the Lab's box (no network, no login) in a copy of the repo, once for each case. The case's name is in <code className="font-mono">$CASE</code>; files go in <code className="font-mono">$OUT</code>. No model is called.</p>
      <div className="grid gap-3 md:grid-cols-2">
        <Code side="A" label="Command A">{String(change.a ?? '')}</Code>
        <Code side="B" label="Command B">{String(change.b ?? '')}</Code>
      </div>
      <Code label="Score script: gets the output folder of one side of one case and prints one number">{own.score}</Code>
      <dl className="grid gap-1 text-sm">
        <Row label="Cases:">{cases}</Row>
        <Row label="The score is in:">{own.unit}, {own.better === 'lower' ? 'lower' : 'higher'} is better</Row>
        <Row label="Time limit:">{own.time_limit_s} seconds for each command</Row>
        <Row label="Commit:"><code className="font-mono text-xs">{own.commit ? own.commit.slice(0, 12) : 'written when the draft is saved'}</code></Row>
        {own.checked.length > 0 ? <Row label="Tried with check, not used:">{own.checked.join(', ')}</Row> : null}
      </dl>
    </div>
  )
}
