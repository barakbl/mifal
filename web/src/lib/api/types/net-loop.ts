// Safety net gauge loop (mirrors server/src/mifal/schemas/net_loop.py; docs/safety-net.md)
export type DeadCodeStatus = 'waiting' | 'confirmed' | 'rejected'

export interface SuspectedBug { id: string; scenario: string; observed: string; why: string; ticket: number | null }
export interface DeadCode { id: string; file: string; lines: number[]; reason: string; status: DeadCodeStatus }
export interface NetGauges { surface: number | null; reach: number | null; mutation: number | null }

export interface NetLoopState {
  issue: number
  stop: { state: string; reason: string }
  gauges: NetGauges
  spent_usd: number
  bugs: SuspectedBug[]
  dead_code: DeadCode[]
  uncovered: string[]
  unavailable: Record<string, string>
  round_open: boolean
}
