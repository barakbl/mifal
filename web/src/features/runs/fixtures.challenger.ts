import type { Scorecard, ScorecardOut, SeenBefore } from '@/lib/api/types'

/** A stored scorecard (#1207) with every section known; `over` replaces fields. */
export function makeScorecard(over: Partial<Scorecard> = {}): Scorecard {
  return {
    ticket: '1200', seq: 1,
    result: { status: 'succeeded', error_reason: null },
    plan: { planner_steps: 1, questions_asked: 2, questions_settled_by: { owner: 1, coder_decides: 1, skipped: 0, manager: 0 }, planner_reruns: {}, coder_departures: 0 },
    code: { coder_steps: 1, turns: 12, limits_hit: 0, failed_checks: {}, repairs: 0, flake_reruns: 0 },
    review: { rounds: 1, serious_findings: {} },
    merge: { ci_reruns: 0, conflict_rounds: 0 },
    help: { manager_actions: 0, inspector_notes: 0, owner_reruns: 0 },
    money: { cost_usd: 3.5, by_role: { coder: 2.5, planner: 0.5, reviewer: 0.5 }, brain_bytes_per_prompt: 1200 },
    rework: { steps: 0, cost_usd: 0, run_cost_usd: 3.5, share: 0, ticket_prior_runs: 0 },
    clean_pass: true,
    rework_origin: null,
    ...over,
  }
}

export function makeScorecardOut(card: Scorecard = makeScorecard(), seen?: SeenBefore): ScorecardOut {
  return { ticket: card.ticket ?? '1200', seq: card.seq ?? 1, version: 1, built_at: '2026-12-20T10:00:00+00:00', scorecard: card, seen_before: seen ?? null }
}

export const REWORK: Partial<Scorecard> = {
  clean_pass: false, rework_origin: 'plan',
  plan: { planner_steps: 2, questions_asked: 3, questions_settled_by: { owner: 2, coder_decides: 1, skipped: 0, manager: 0 }, planner_reruns: { review: 1 }, coder_departures: 1 },
  code: { coder_steps: 3, turns: 40, limits_hit: 0, failed_checks: { tests: 2 }, repairs: 0, flake_reruns: 0 },
  review: { rounds: 2, serious_findings: { security: { total: 2, fixed: 1, not_confirmed: 1, raised_again: 0, open_at_delivery: 0, not_reached: 0 } } },
  help: { manager_actions: 1, inspector_notes: 0, owner_reruns: 0 },
  rework: { steps: 4, cost_usd: 2.1, run_cost_usd: 6, share: 0.35, ticket_prior_runs: 0 },
}

export const FAILED: Partial<Scorecard> = {
  ...REWORK, clean_pass: false, rework_origin: 'environment',
  result: { status: 'failed', error_reason: 'checks failed: tests' },
  rework: { steps: 5, cost_usd: 6, run_cost_usd: 6, share: 1, ticket_prior_runs: 2 },
}
