import { LoaderCircleIcon } from 'lucide-react'
import { BoardStep } from '@/features/triage/BoardStep'
import type { TriageSuggestion, WorkflowSummary } from '@/lib/api/types'

/**
 * The last step of the new-ticket form: which board the ticket goes to. Haiku's suggestion (reason, runner-ups) is the
 * same one the triage screen shows; without one the person picks. The three save buttons live in the dialog footer.
 */
export function NewTicketBoardStep({
  suggestion, pending, error, boards, boardsPending, board, onPick, count,
}: {
  suggestion: TriageSuggestion | null
  pending: boolean
  error: string | null
  boards: WorkflowSummary[]
  boardsPending: boolean
  board: string | null
  onPick: (id: string) => void
  /** how many tasks the form holds: one board for all of them */
  count: number
}) {
  return (
    <div data-testid="ticket-board-step" className="flex flex-col gap-4">
      <div>
        <h2 className="text-base font-semibold">Which board?</h2>
        <p className="mt-1 text-sm text-muted-foreground">
          {count > 1 ? `All ${count} tasks and their umbrella go to the same board.` : 'Every new ticket gets a board before it lands on one.'}{' '}
          Save untriaged to decide later on the Triage page.
        </p>
      </div>
      {(pending || boardsPending) ? (
        <p data-testid="ticket-board-pending" className="inline-flex items-center gap-2 text-sm text-muted-foreground">
          <LoaderCircleIcon className="size-4 animate-spin" aria-hidden /> Haiku is picking a board…
        </p>
      ) : (
        <>
          {error && <p role="alert" data-testid="ticket-board-error" className="text-sm break-words text-status-fail-text">Could not get a suggestion: {error}</p>}
          <BoardStep suggestion={suggestion} boards={boards} board={board} onPick={onPick} embedded quiet={!!error} />
        </>
      )}
    </div>
  )
}
