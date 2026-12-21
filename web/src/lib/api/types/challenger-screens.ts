// What the Challenger's numbers on the dashboard, the Knowledge page and the Inbox read (#1203): the five numbers per
// scope (`GET /api/dashboard/challenger`), the Challenger's own numbers (`/own`), the applied-change markers, the own
// actions and the fact checks. Server: schemas/challenger_numbers.py, challenge.py, fact_check.py.

export interface ChallengerBrainNumbers { notes: number | null; mean_bytes_per_prompt: number | null; reasoned_share: number | null }

export interface ChallengerPeriod {
  state: 'ok' | 'not_enough_data'
  merged_tickets: number
  runs: number
  clean_pass_rate: number | null
  rework_share: number | null
  cost_per_ticket_usd: number | null
  brain: ChallengerBrainNumbers
  needed_help_share: number | null
}

export interface ChallengerPoint extends ChallengerPeriod { start: string }

export interface ChallengerScope { repo: string; current: ChallengerPeriod; previous: ChallengerPeriod; series: ChallengerPoint[] }

export interface ChallengerNumbers { from: string; to: string; bucket: 'week' | 'day'; min_tickets: number; scopes: ChallengerScope[] }

export interface ChallengerHitRate { n: number; k: number; rate: number | null; few: boolean }

/** `GET /api/dashboard/challenger/own`: summed over the repos; the two gains are never added up. */
export interface ChallengerOwn {
  days: number
  opened: number
  proven: number
  not_proven: number
  accepted: number
  dismissed: number
  own_actions: number
  undone: number
  hit_rate: ChallengerHitRate
  oldest_waiting_days: number | null
  gains: { measured_usd_week: number; estimated_usd_week: number }
}

/** One applied change, drawn as a diamond on the chart. */
export interface ChallengeMarker {
  challenge_id: number
  kind: string
  title: string
  applied_at: string
  status: string
  outcome: string | null
  metric: string
  direction: string
  undone: boolean
}

export interface ChallengeAction {
  id: number
  at: string
  action: string
  note: string
  title: string
  why: string
  challenge_id: number | null
  undone: boolean
  undoable: boolean
  /** the Inbox notice of the action ends then (7 days after it) */
  undo_until: string | null
}

export interface ChallengeActions { count: number; limit: number; actions: ChallengeAction[] }

export interface ChallengeUndoResult { undone: boolean; event: number; action: string; note: string }

export interface FactCheck {
  id: number
  subject_kind: 'note' | 'challenge' | string
  subject: string
  author: string
  last_result: 'holds' | 'flipped' | 'error' | 'timeout' | null
  last_at: string | null
  last_output: string
  created_at: string
  /** waiting: the owner has not allowed the script yet, it never runs; denied: it never runs (#1265) */
  approval: 'approved' | 'waiting' | 'denied'
  /** one sentence: what the script shows */
  proves: string
  answered_by: string | null
  answered_at: string | null
}

/** The Inbox draws a Challenger item from this (`AttentionItem.challenger`). */
export interface AttentionChallenger {
  look: 'your_call' | 'owner' | 'did_not_work' | 'retired_note' | 'requests' | 'fact_check_approval'
  challenge_id: number | null
  action_id: number | null
  target: string
  title: string
  claim: string
  evidence_level: number
  evidence_count: number
  cost_amount: number | null
  cost_unit: string
  cases: string[]
  case_count: number
  why: string
  undo_until: string | null
  /** `requests`: how many requests of the card wait for an answer */
  request_count?: number
}
