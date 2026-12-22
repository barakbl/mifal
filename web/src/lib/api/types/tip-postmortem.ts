// Mirrors server/src/mifal/schemas/tip_postmortem.py: the post-mortem of the Planner's Coder tips (#1309).

import type { DashEffortComparison } from './dashboard'

export type TipVerdictKey = 'too_low' | 'too_high' | 'right' | 'cant_tell'

export interface TipRound {
  n: number
  /** base | check | review | unknown | flaky | environment | limit | conflict | sendback */
  kind: string
  text: string
  /** false: a flaky test, the environment, a limit, a merge conflict or the owner's own wish */
  counts: boolean
}

export interface TipCorrection { verdict: TipVerdictKey; note: string; at: string }

export interface TipVerdictRow {
  ref: string
  ticket: string
  seq: number
  title: string | null
  started_at: string | null
  tip: string
  why: string
  hard: boolean
  ran: string | null
  status: string
  rounds: TipRound[]
  counted_rounds: number
  rule_verdict: TipVerdictKey
  reason: string
  correction: TipCorrection | null
  /** the effective verdict: the correction when there is one */
  verdict: TipVerdictKey
  rule_ids: string[]
}

export interface TipRule { id: string; text: string; pattern: string; accepted_at: string; postmortem: string | null }

export interface TipRuleEffect {
  rule_id: string
  status: 'not_enough' | 'helped' | 'did_not_help'
  before_runs: number
  after_runs: number
  before_share: number | null
  after_share: number | null
}

export interface PostmortemPattern { text: string; verdict: TipVerdictKey; tickets: string[] }

export interface PostmortemRule {
  text: string
  pattern: string
  wrong_tickets: string[]
  right_tickets: string[]
  covers_wrong: number
  total_wrong: number
  would_flip: number
  state: 'proposed' | 'accepted' | 'rejected'
}

export interface Postmortem {
  id: string
  from: string
  to: string
  created_at: string
  estimate_usd: number
  cost_usd: number
  /** did high effort help: written by code from the numbers */
  answer_1: string
  enough: boolean
  patterns: PostmortemPattern[]
  dropped_patterns: number
  dropped_rules: number
  rules: PostmortemRule[]
  next: 'keep' | 'off' | 'longer'
  next_text: string
  runs: number
}

export interface TipReport {
  from: string
  to: string
  rows: TipVerdictRow[]
  counts: Record<TipVerdictKey, number>
  comparison: DashEffortComparison
  estimate_usd: number
  running: boolean
  rules: TipRule[]
  rule_effects: TipRuleEffect[]
  postmortems: Postmortem[]
}

export interface TipReportParams { from?: string; to?: string; tz?: string }
