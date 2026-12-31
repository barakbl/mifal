import type { Handoff, StepStatus } from './runs'

/** #1583: one step of a lane's ticket, built by the Coder in a session of its own */
export interface LaneStep {
  n: number
  title: string
  status: StepStatus
  step: string | null
  before: string | null
  commit: string | null
  session_done: boolean
  summary: string
  handoff: Handoff | null
  started_at: string | null
  finished_at: string | null
  duration_ms: number | null
  cost_usd: number
}
