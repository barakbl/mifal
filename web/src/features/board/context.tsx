import { createContext, useContext } from 'react'
import type { BoardColumn } from '@/lib/api/types'
import type { BoardActions } from './hooks'
import type { CardAction } from './lib'

export interface PendingConfirm {
  kind: 'cancel' | 'backlog' | 'rerun' | 'retry' | 'ready'
  number: number
  /** `ready`: the card the move goes before */
  before?: number | null
}

export interface BoardCtxValue {
  /** the workflow whose board this is */
  workflow: string
  /** owner/name of the board's repo (null before the first sync) */
  repo?: string | null
  columns: Map<string, BoardColumn>
  actions: BoardActions
  /** open the run sheet / issue preview for a card */
  openCard: (number: number, run: { ticket: string; seq: number } | null) => void
  openRun: (ticket: string, seq: number) => void
  /** open the answer panel of a card waiting in the Review column */
  openReview: (number: number) => void
  confirm: (c: PendingConfirm) => void
  /** drag and drop is only wired up on desktop-class pointers */
  dnd: boolean
  /** the merge manager is on (global setting): the Merge button and the "Mark reviewed" actions show */
  merge?: boolean
  runAction: (action: CardAction, number: number) => void
  /** stacked umbrellas: open an issue's preview (a sub-ticket row of an umbrella card) */
  openIssue?: (number: number) => void
  /** stacked umbrellas: umbrella number -> sub-ticket runs that wait only for a free slot (from the runtime status) */
  waitingForSlot?: Record<string, number>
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
