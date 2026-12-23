// The Challenger's run scorecard (#1207, server/src/mifal/schemas/scorecard.py), the weekly budget (#1212) and the
// bug-cause guess (#1215, server/src/mifal/schemas/challenge.py). Any scorecard field may be the string "unknown".

export type Unknown = 'unknown'

/** `scorecard` of `GET /scorecards/{ticket}/{seq}`: the builder's JSON (server/src/mifal/runtime/scorecard.py). A
 *  section, or a number in it, may be "unknown"; read it through `features/runs/lib/challengerView.ts`. */
export interface Scorecard {
  ticket?: string
  seq?: number
  result?: { status?: string; error_reason?: string | null } | Unknown
  plan?: {
    planner_steps?: number | Unknown
    questions_asked?: number | Unknown
    questions_settled_by?: Record<string, number> | Unknown
    planner_reruns?: Record<string, number>
    coder_departures?: number | Unknown
  } | Unknown
  code?: {
    coder_steps?: number | Unknown
    turns?: number | Unknown
    limits_hit?: number | Unknown
    failed_checks?: Record<string, number> | Unknown
    repairs?: number | Unknown
    flake_reruns?: number | Unknown
  } | Unknown
  review?: { rounds?: number | Unknown; serious_findings?: Record<string, Record<string, number>> | Unknown } | Unknown
  merge?: { ci_reruns?: number | Unknown; conflict_rounds?: number | Unknown } | Unknown
  help?: { manager_actions?: number | Unknown; inspector_notes?: number | Unknown; owner_reruns?: number | Unknown } | Unknown
  money?: { cost_usd?: number | Unknown; by_role?: Record<string, number> | Unknown; brain_bytes_per_prompt?: number | Unknown } | Unknown
  rework?: { steps?: number | Unknown; cost_usd?: number | Unknown; run_cost_usd?: number | Unknown; share?: number | Unknown; ticket_prior_runs?: number | Unknown } | Unknown
  clean_pass?: boolean | Unknown
  rework_origin?: string | null | Unknown
}

/** #1312 D22: other failed runs of the last `days` days with the same reason, the newest few as links. */
export interface SeenBefore {
  count: number
  days: number
  runs: { ticket: string; seq: number; finished_at: string }[]
}

export interface ScorecardOut {
  ticket: string
  seq: number
  version: number
  built_at: string
  scorecard: Scorecard
  seen_before?: SeenBefore | null
}

export interface RegressionCandidate { ticket: number; pr: number | null; sha: string; files: string[]; reason: string; merged_at?: string | null }
export interface RegressionGuess { ticket: number; why: string; cost_usd: number }
export interface RegressionEvent { id: number; at: string; kind: 'guessed' | 'confirmed' | 'changed' | 'not_regression' | 'auto' | string; who: string; caused_by: number | null; source: string | null; why: string }
/** `caused_by` 0 = "not a regression", null = not decided. */
export interface Regression {
  number: number
  caused_by: number | null
  source: string | null
  candidates: RegressionCandidate[]
  guess: RegressionGuess | null
  blocked: string | null
  computed_at: string
  events: RegressionEvent[]
}
export interface RegressionAnswer { number: number; caused_by: number; source: string }

/** The slice of `GET /challenges/budget` the meter shows. */
export interface ChallengeBudgetMeter { week: string; resets_at: string; cap_usd: number; spent_usd: number; remaining_usd: number; blocked: { reason: string; message: string } | null }
/** The slice of a challenge the run panel shows ("after a look"). */
export interface RunChallenge { id: number; target: string; title: string; state: string; created_at: string; evidence: { type: string; ref: string }[] }
