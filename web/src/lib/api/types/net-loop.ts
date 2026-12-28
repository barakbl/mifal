import type { ChildTicket, GaugeName, Gauges, LoopStatus, Mutant, NetRound, PauseReason } from './net'

// Safety net gauge loop (mirrors server/src/mifal/schemas/net_loop.py; docs/safety-net.md)
export type DeadCodeStatus = 'waiting' | 'confirmed' | 'rejected'

export interface SuspectedBug { id: string; scenario: string; observed: string; why: string; ticket: number | null }
export interface DeadCode { id: string; file: string; lines: number[]; reason: string; status: DeadCodeStatus }
export interface NetGauges { surface: number | null; reach: number | null; mutation: number | null }

/** One program of the repo and how the same tests did against it */
export interface ProgramResult { name: string; passed: number; failed: number; reason: string }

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
  user_paused: boolean
  /** what comes next, in plain words */
  next_step: string
  measuring: boolean
  missing: string[]
  programs: ProgramResult[]
  /** the program reach and mutation were measured on ("" = the only one) */
  measured_on: string
  result_sent: boolean
}
