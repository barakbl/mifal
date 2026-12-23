// The Challenger's challenges, budget and dropped count (docs/challenger.md): /api/repos/{repo}/challenges

export type ChallengeTarget = 'brain' | 'run' | 'setup' | 'owner'
export type ChallengeState = 'new' | 'testing' | 'your_call' | 'applied' | 'closed'
export type ChallengeOutcome = 'worked' | 'did_not_work' | 'dismissed' | 'not_proven'
export type ChallengeProposalKind = 'ticket_draft' | 'setting_change' | 'own_action' | 'none'

export interface ChallengeEvidence {
  type: string // run | step | finding | note
  ref: string
  fact: string
}

/** #1219: what an applied change should improve, and by when it is judged. */
export interface ChallengeEffect {
  text: string
  metric: string
  direction: string
  size: number
  window_days: number
  applied_at: string
  due_at: string
  status: string // pending | worked | did_not_work
  baseline?: number | null
  result?: number | null
  undone_at?: string | null
}

/** #1281: the three plain texts of a card, always filled, at most 2 short sentences each. */
export interface ChallengePlain {
  /** In short: what was found and what is proposed */
  summary: string
  /** What you get: what is better after the change */
  gain: string
  /** The risk: what can go wrong, and how sure this is */
  risk: string
}

/** #1289: what the main button costs for a typical piece of work (not this one), the estimate kept on the click and the real cost. */
export interface ChallengeCostEstimate {
  /** the line of an open card with a proposal; null for a card about the owner or one that is not open */
  text: string | null
  stored: { median: number; low: number; high: number; n: number; at: string } | null
  /** all the runs of the linked ticket, stored when it merged */
  real_usd: number | null
  /** "Estimated about $3 ($2 to $5), it cost $4.10." on an applied or closed card */
  summary: string | null
}

export interface ChallengeCostEstimates {
  cards: number
  inside_range: number
  median_ratio: number | null
  text: string
}

/** #1312 D8: the newest fact check linked to a card; `result` is `running` until it has one. */
export interface ChallengeCardFactCheck {
  id: number
  result: 'holds' | 'flipped' | 'error' | 'timeout' | 'running' | string
  at: string | null
}

export interface Challenge {
  id: number
  target: ChallengeTarget
  kind: string
  subject: string
  pattern_key: string
  /** always a question */
  title: string
  claim: string
  evidence: ChallengeEvidence[]
  /** 1 seen in the data, 2 shown by a fact check, 3 proven by replay (reserved) */
  evidence_level: number
  proposal_kind: ChallengeProposalKind
  proposal_text: string
  /** an own action of an `own_action` proposal (retire_note, filler_off, filler_on, queue_rewrite), or empty */
  action?: string
  /** the note the action is for, or empty */
  action_note?: string
  trade: string
  /** how the challenge itself may be wrong */
  ugly: string
  plain: ChallengePlain
  cost_estimate?: ChallengeCostEstimate
  cost_amount: number | null
  cost_unit: string
  state: ChallengeState
  outcome: ChallengeOutcome | null
  linked_ticket: number | null
  linked_fact_checks: string[]
  created_at: string
  updated_at: string
  effect?: ChallengeEffect | null
  /** #1312: null or missing on a card with no fact check (older servers send neither field) */
  fact_check?: ChallengeCardFactCheck | null
  /** when a Your call card came to Your call */
  waiting_since?: string | null
}

export interface ChallengeBudgetBlocked {
  reason: string // budget_cap
  message: string // the `error: ... next: ...` line
}

export interface ChallengeBudgetChallenge {
  challenge_id: number | null
  title: string
  spent_usd: number
}

export interface ChallengeBudgetWeek {
  week: string
  starts_at: string
  spent_usd: number
}

export interface ChallengeBudgetLedgerRow {
  at: string
  kind: string
  status: string // reserved | booked
  billing: string // api | subscription
  amount_usd: number
  challenge_id: number | null
  title: string
  /** #1312 D20: the model paid work runs on; missing or empty for free work */
  model?: string
}

/** #1312 D20: a line of the By kind table; `free` work has no cost. */
export interface ChallengeBudgetKind {
  kind: string
  count: number
  spent_usd: number
  share: number
  free: boolean
}

/** `GET /challenges/budget`: this week's meter and the past weeks. */
export interface ChallengeBudget {
  week: string
  week_starts_at: string
  resets_at: string
  cap_usd: number
  spent_usd: number
  reserved_usd: number
  remaining_usd: number
  by_kind: Record<string, number>
  by_challenge: ChallengeBudgetChallenge[]
  by_billing: Record<string, number>
  /** #1312: missing from an older server */
  kinds?: ChallengeBudgetKind[]
  blocked: ChallengeBudgetBlocked | null
  /** 8 weeks, oldest first, this week last */
  weeks: ChallengeBudgetWeek[]
  /** this week's ledger lines, newest first */
  ledger: ChallengeBudgetLedgerRow[]
  /** #1289: how good the cost estimates were, once at least 5 cards have both numbers */
  cost_estimates?: ChallengeCostEstimates | null
}

/** The newest saved look at a run (`GET /challenges/last-look`); `reason` is set for a failed look. */
export interface ChallengeLastLook {
  run: string
  at: string
  outcome: string
  reason: string
  cost_usd: number
}

export interface ChallengeDropped {
  /** this week's drops: resets on Monday */
  dropped: number
  items?: { at: string; title: string; reason: string }[]
}
