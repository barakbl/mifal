import { createContext, useContext } from 'react'
import type { BoardColumn, NetView } from '@/lib/api/types'
import type { BoardActions } from './hooks'
import type { ManagerNoteData } from './noteFor'
import type { CardAction } from './lib'

export interface PendingConfirm {
  kind: 'cancel' | 'backlog' | 'triage' | 'rerun'
  number: number
}

export interface BoardCtxValue {
  /** the workflow whose board this is */
  workflow: string
  /** owner/name of the board's repo (null before the first sync) */
  repo?: string | null
  columns: Map<string, BoardColumn>
  actions: BoardActions
  /** open the run sheet / issue preview for a card */
  openCard: (number: number, run: { ticket: string; seq: number } | null, hash?: string) => void
  openRun: (ticket: string, seq: number) => void
  /** open the answer panel of a card waiting in the Review column */
  openReview: (number: number) => void
  confirm: (c: PendingConfirm) => void
  /** drag and drop is only wired up on desktop-class pointers */
  dnd: boolean
  /** the merge manager is on (global setting): the Merge button and the "Mark reviewed" actions show */
  merge?: boolean
  /** the last completed merge turns in seconds (the ETA's history) */
  turnSeconds?: number[]
  /** when the merge turn in progress began (the ETA of the cards in line counts what remains of it) */
  mergeHeadStartedAt?: string | null
  /** the board verifies merged PRs in production: the steps row ends with Deploy and Verify */
  prodVerify?: boolean
  /** `tests_in: ci` (#852): the stage line reads In line / CI running / Merging and the steps row has no Tests */
  ciMerge?: boolean
  runAction: (action: CardAction, number: number) => void
  /** merge line: which of Move up / down / to top the card can do right now (undefined = all) */
  lineMoves?: (number: number) => { up: boolean; down: boolean; top: boolean }
  /** stacked umbrellas: open an issue's preview (a sub-ticket row of an umbrella card) */
  openIssue?: (number: number) => void
  /** stacked umbrellas: umbrella number -> sub-ticket runs that wait only for a free slot (from the runtime status) */
  waitingForSlot?: Record<string, number>
  /** the approved safety nets of the repo by issue number: their umbrella card shows the net */
  nets?: Map<number, NetView>
  /** the board manager's note for each card that has one (#414), and Undo of its automatic action */
  managerNotes?: Map<number, ManagerNoteData>
  managerUndo?: (eventId: number) => void
  /** the action event whose Undo is in flight */
  managerUndoing?: number | null
}

export const BoardCtx = createContext<BoardCtxValue | null>(null)

export function useBoardCtx(): BoardCtxValue {
  const v = useContext(BoardCtx)
  if (!v) throw new Error('BoardCtx missing')
  return v
}

/** Same as `useBoardCtx` but returns null outside the board (used by components that also render in tests). */
export function useBoardCtxOptional(): BoardCtxValue | null {
  return useContext(BoardCtx)
}
