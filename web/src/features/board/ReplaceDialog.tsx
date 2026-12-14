import { useRef, useState } from 'react'
import { AlertDialog, AlertDialogContent, AlertDialogDescription, AlertDialogHeader, AlertDialogTitle } from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import type { ReplaceFacts } from '@/lib/api/types/issues'

/** Labels wrap on a narrow screen instead of clipping; the button stays at least 44 px tall. */
const WRAP = 'max-md:h-auto max-md:min-h-11 max-md:w-full max-md:flex-wrap max-md:justify-center max-md:gap-1 max-md:whitespace-normal max-md:py-2'

const mark =(ok: boolean) => (ok ? '✓' : '✗')

const CI: Record<string, string> = { pending: 'CI running', success: 'CI passed', failure: 'CI failed' }

function duration(ms: number): string {
  const min = Math.round(ms / 60000)
  return min >= 60 ? `~${Math.round(min / 60)} h` : `~${Math.max(min, 1)} min`
}

/** The facts line: only what the server knew. */
export function factsLine(f: ReplaceFacts): string {
  const parts: string[] = []
  if (f.head_sha) parts.push(`head ${f.head_sha.slice(0, 7)}`)
  const checks = [f.typecheck !== undefined && `typecheck ${mark(f.typecheck)}`, f.tests !== undefined && `tests ${mark(f.tests)}`].filter(Boolean)
  if (checks.length) parts.push(checks.join(' '))
  if (f.ci) parts.push(CI[f.ci] ?? `CI ${f.ci}`)
  if (f.run) {
    const what = f.run.status === 'cancelled' ? 'cancelled' : f.run.status === 'succeeded' ? 'finished' : 'failed'
    parts.push(`last run ${what}${f.run.failed_step ? ` in ${f.run.failed_step}` : ''}`)
  }
  return parts.join(' · ')
}

/** "PR #N already has this ticket's work": Continue on it, Start over and replace it, or Cancel. Continue is the
 * default; the server recommends one by how far the last run got. A reset keeps the old head as a ref and comments on the PR. */
export function ReplaceDialog({
  facts, issue, onContinue, onStartOver, onCancel,
}: { facts: ReplaceFacts | null; issue?: number; onContinue: () => void; onStartOver: () => void; onCancel: () => void }) {
  const continueRef = useRef<HTMLButtonElement>(null)
  // Keep the last facts so the title does not read "PR #undefined" while the dialog fades out.
  const [kept, setKept] = useState<ReplaceFacts | null>(facts)
  if (facts && facts !== kept) setKept(facts)
  const [keptIssue, setKeptIssue] = useState(issue)
  if (facts && issue !== undefined && issue !== keptIssue) setKeptIssue(issue)
  const f = facts ?? kept
  const number = issue ?? keptIssue
  const line = f ? factsLine(f) : ''
  const seq = f?.run?.seq
  const stopped = f?.run?.status !== undefined && f.run.status !== 'succeeded'
  const cost = f?.estimate
  const costText = cost ? [cost.duration_ms ? duration(cost.duration_ms) : null, cost.cost_usd ? `~$${cost.cost_usd.toFixed(2)}` : null].filter(Boolean).join(', ') : ''
  const why = (which: 'continue' | 'start_over') => f?.recommend === which && f.recommend_why
  const badge = (which: 'continue' | 'start_over', tone: string) =>
    f?.recommend === which && (
      <span aria-hidden className={`ml-2 shrink-0 rounded-full px-2 py-0.5 align-middle text-xs font-medium ${tone}`} data-testid={`replace-recommended-${which}`}>
        Recommended
      </span>
    )
  return (
    <AlertDialog open={facts !== null} onOpenChange={(o) => !o && onCancel()}>
      <AlertDialogContent data-testid="replace-dialog" initialFocus={continueRef} className="data-[size=default]:sm:max-w-md">
        <AlertDialogHeader>
          <AlertDialogTitle>
            {number ? `Retry #${number}: ` : ''}PR #{f?.pr} already has this ticket's work
          </AlertDialogTitle>
          <AlertDialogDescription data-testid="replace-facts">{line || 'Choose how to go on.'}</AlertDialogDescription>
        </AlertDialogHeader>
        <div className="flex flex-col gap-4">
          <div className="flex flex-col gap-1.5">
            <Button ref={continueRef} className={WRAP} data-testid="replace-continue" aria-describedby="replace-help-continue" onClick={onContinue}>
              Continue on PR #{f?.pr}
              {badge('continue', 'bg-primary-foreground/20 text-primary-foreground')}
            </Button>
            <p id="replace-help-continue" className="text-sm text-muted-foreground">
              Same branch, keeps the PR. Nothing is thrown away.{stopped && seq ? ` Picks up where run ${seq} stopped.` : ''}
              {why('continue') && <> <span data-testid="replace-why-continue">{why('continue')}</span></>}
            </p>
          </div>
          <div className="flex flex-col gap-1.5">
            <Button variant="destructive" className={WRAP} data-testid="replace-confirm" aria-describedby="replace-help-start_over" onClick={onStartOver}>
              Start over and replace PR #{f?.pr}
              {badge('start_over', 'bg-destructive/20 text-destructive')}
            </Button>
            <p id="replace-help-start_over" className="text-sm text-muted-foreground">
              Rebuilds from the base branch with a new plan and Coder{costText ? ` (${costText})` : ''}. The current head is saved as a ref and the PR gets a comment. Use this when the code on the PR is wrong.
              {why('start_over') && <> <span data-testid="replace-why-start_over">{why('start_over')}</span></>}
            </p>
          </div>
        </div>
        <Button variant="outline" className="max-md:h-11 max-md:w-full" data-testid="replace-cancel" onClick={onCancel}>
          Cancel
        </Button>
      </AlertDialogContent>
    </AlertDialog>
  )
}
