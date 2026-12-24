import { formatCost } from '@/lib/format-run'
import type { LabListItem } from '@/lib/api/types'
import { ErrorBox } from './ErrorBox'
import { formatLabDate, VERDICT_CLOSED } from './lib'
import { Step, Timeline } from './Timeline'

const LOADS = <p className="text-muted-foreground">Loads with the progress.</p>

/**
 * The timeline of a running or paused experiment whose own read failed (R15): the list row still knows the question, the number of
 * tickets and the limit, so the three earlier steps stay, folded. The Run step holds the error with Try again, and no progress and no
 * Stop, because neither is known. The experiment itself goes on.
 */
export function RunningError({ item, message, onRetry, retrying }: { item: LabListItem; message: string; onRetry: () => void; retrying: boolean }) {
  const tickets = item.progress?.tickets
  const signed = item.locked_at ? formatLabDate(item.locked_at) : undefined
  return (
    <Timeline>
      <Step id="question" title="Question" kind="done" date={formatLabDate(item.created)} summary="Why it was asked and what is known">{LOADS}</Step>
      <Step id="plan" title="Plan" kind="done" date={signed} summary={tickets ? `The plan, ${tickets} tickets` : 'The plan'}>{LOADS}</Step>
      <Step id="approval" title="Approval" kind="done" date={signed} summary={item.budget_usd == null ? 'Signed by you' : `Signed by you, up to ${formatCost(item.budget_usd)}`}>{LOADS}</Step>
      <Step id="run" title="Run" kind="current" defaultOpen>
        <ErrorBox title="The progress could not be loaded." hint="The experiment itself goes on. Try again to see how far it is." message={message} onRetry={onRetry} retrying={retrying} />
      </Step>
      <Step id="verdict" title="Verdict" kind="next" summary={VERDICT_CLOSED} />
    </Timeline>
  )
}
