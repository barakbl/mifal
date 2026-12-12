import type { ChildTicket, GaugeName, Gauges, LoopStatus, Mutant, NetRound, PauseReason } from './net'

// Safety net gauge loop (mirrors server/src/mifal/schemas/net_loop.py; docs/safety-net.md)
export type DeadCodeStatus = 'waiting' | 'confirmed' | 'rejected'

export interface SuspectedBug { id: string; scenario: string; observed: string; why: string; ticket: number | null }
export interface DeadCode { id: string; file: string; lines: number[]; reason: string; status: DeadCodeStatus }
export interface NetGauges { surface: number | null; reach: number | null; mutation: number | null }

export interface NetLoopState {
  issue: number
  stop: { state: LoopStatus; reason: string }
  gauges: Gauges
  rounds: NetRound[]
  children: ChildTicket[]
  spent_usd: number
  paused_reason: PauseReason | null
  bugs: SuspectedBug[]
  dead_code: DeadCode[]
  survivors: Mutant[]
  weak: string[]
  uncovered: string[]
  unavailable: Partial<Record<GaugeName, string>>
  round_open: boolean
  check_step: string[] | null
}
