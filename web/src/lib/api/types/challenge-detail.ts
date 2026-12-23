// One challenge in full, the owner's rulings, fact checks and the look request (#1202, docs/challenger.md).
import type { Challenge } from './challenge'
import type { FactCheck } from './challenger-screens'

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

/** What a look asked the owner for (#1264): a web page (the whole URL) or more budget. */
export interface ChallengeRequest {
  id: number
  challenge_id: number
  kind: 'web_page' | 'budget'
  url: string
  amount_usd: number | null
  why: string
  /** open | allowed | denied | failed */
  state: 'open' | 'allowed' | 'denied' | 'failed'
  /** failed: why the page could not be downloaded (an `error: ... next: ...` line) */
  reason: string
  answered_by: string | null
  answered_at: string | null
  created_at: string
}

/** `POST /challenges/{id}/requests/{rid}/answer` */
export interface ChallengeRequestAnswered {
  request: ChallengeRequest
  open_requests: number
  /** the second look this answer started (the last answer, with something allowed) */
  second_look: ChallengeLookResult | null
}

/** `GET /challenges/{id}`: the card with its events and cases. */
/** #1312 D17: where a pending effect stands now, measured for the open drawer only */
export interface ChallengeStanding {
  value: number | null
  /** how many runs the number rests on */
  n: number
  since: string
}

export interface ChallengeDetail extends Challenge {
  standing?: ChallengeStanding | null
  linked_note?: string | null
  followup?: ChallengeFollowup | null
  events: ChallengeEvent[]
  cases: ChallengeCase[]
  requests?: ChallengeRequest[]
  /** all answered, something allowed, and no second look made a card: it can be run again (#1264) */
  second_look_pending?: boolean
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
  /** #1312 D19: the cases of the newest other card of the pattern now; null or missing when there is none */
  cases_now?: number | null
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

export interface FactCheckDetail extends FactCheck {
  script: string
  expect_exit: number
  expect_contains: string
  timeout_s: number
  files: string[]
  due_at: string | null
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
  cost_usd?: number
  what_happened?: string
  /** how many requests the look stored as open (#1264) */
  requests?: number
}
