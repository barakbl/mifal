import { screen } from '@testing-library/react'
import type userEvent from '@testing-library/user-event'
import type { SuggestBoardResponse, WorkflowSummary } from '@/lib/api/types'

/** The boards and Haiku's answer the new-ticket dialog tests mock (`api.listWorkflows`, `api.suggestBoard`). */
export const BOARDS = [
  { meta: { id: 'default', name: 'Default', description: '', active_version: 1 } },
  { meta: { id: 'other', name: 'Other', description: '', active_version: 1 } },
] as unknown as WorkflowSummary[]

export const SUGGESTION: SuggestBoardResponse = {
  suggestion: { board: 'default', reason: 'Fits the default board', confidence: 0.9, runner_ups: [{ board: 'other', confidence: 0.3 }] },
}

/** The form's last move: "Choose board", then wait for Haiku's answer. */
export async function chooseBoard(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByTestId('ticket-choose-board'))
  await screen.findByTestId('ticket-board-step')
  await screen.findByTestId('triage-suggested')
}
