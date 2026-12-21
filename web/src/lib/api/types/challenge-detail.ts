// One challenge in full, the owner's rulings, fact checks and the look request (#1202, docs/challenger.md).
import type { Challenge } from './challenge'

export interface ChallengeFollowup {
  ticket: number
  merged_at: string | null
  /** retired | already_retired | not_fixed | over_limit | error */
  result: string | null
}

export interface ChallengeEvent {
  id: number
  at: string
  kind: string
  from_state: string | null
  to_state: string | null
  who: string
  why: string
  data: Record<string, unknown>
}

export interface ChallengeCase {
  id: number
  run_ref: string
  cost_usd: number | null
  at: string
}

/** `GET /challenges/{id}`: the card with its events and cases. */
export interface ChallengeDetail extends Challenge {
  linked_note?: string | null
  followup?: ChallengeFollowup | null
  events: ChallengeEvent[]
  cases: ChallengeCase[]
}

export interface Ruling {
  id: number
  pattern_key: string
  kind: string
  subject: string
  reason: string
  created_at: string
  /** the cases the pattern had when the ruling was made */
  case_count: number
  challenge_id: number | null
  revoked_at: string | null
  revoked_by: string | null
}

export type FactCheckResult = 'holds' | 'flipped' | 'error' | 'timeout'

export interface FactCheckRun {
  id: number
  at: string
  result: string
  exit_code: number | null
  duration_ms: number
  output_tail: string
  commit: string
}

export interface FactCheck {
  id: number
  subject_kind: string
  subject: string
  script: string
  expect_exit: number
  expect_contains: string
  timeout_s: number
  author: string
  last_result: FactCheckResult | null
  last_at: string | null
  last_output: string
  files: string[]
  due_at: string | null
  created_at: string
}

export interface FactCheckDetail extends FactCheck {
  history: FactCheckRun[]
}

/** `POST /challenges/look`: exactly one of `run` / `challenge_id`; `question` and `subject` are the owner's words. */
export interface ChallengeLookRequest {
  run?: string | null
  challenge_id?: number | null
  question?: string
  subject?: string
}

export interface ChallengeLookResult {
  /** card | joined | note | dropped | failed */
  outcome: string
  challenge_id: number | null
  reason: string
}
