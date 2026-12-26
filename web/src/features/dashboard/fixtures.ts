import type { DashEffortComparison, DashModelComparison, DashPlannerComparison, DashPlannerGroup, DashKpiWindow, DashTipGroup, DashLane, DashRun, DashboardResponse, MergeStageRecord } from '@/lib/api/types'

const iso = (ms: number) => new Date(ms).toISOString()

export function makeRun(over: Partial<DashRun> = {}): DashRun {
  const t = Date.now() - 3 * 3_600_000
  return {
    seq: 1, kind: 'issue', feedback_kind: null, status: 'succeeded', created_at: iso(t), started_at: iso(t), finished_at: iso(t + 1_800_000),
    duration_ms: 1_800_000, waited_ms: 0, cost_usd: 1.25, tokens: { input: 1000, output: 500, cache_read: 8000, cache_write: 2000 }, billing: 'api',
    error_reason: null, pr: null, steps: [
      { id: '01-planner', role: 'planner', node_type: 'agent', status: 'succeeded', started_at: iso(t), finished_at: iso(t + 600_000) },
      { id: '02-coder', role: 'coder', node_type: 'agent', status: 'succeeded', started_at: iso(t + 600_000), finished_at: iso(t + 1_800_000) },
    ], ...over,
  }
}

export function makeLane(over: Partial<DashLane> = {}): DashLane {
  return {
    key: 'widgets:12', repo: 'widgets', repo_name: 'Widgets', workflow: { id: 'default', name: 'Development', color: 'blue' }, explore: false,
    issue_number: 12, title: 'Paginate the table', url: null, running: false, last_activity: iso(Date.now()), runs: [makeRun()], stages: [], ...over,
  }
}

const win = (o: Partial<DashKpiWindow> = {}): DashKpiWindow => ({
  from: iso(0), to: iso(1), finished: 10, succeeded: 8, failed: 1, cancelled: 1, success_pct: 88.9, cost_usd: 12.5,
  tokens: { input: 100, output: 100, cache_write: 200, cache_read: 600 }, billing_api: 10, billing_subscription: 0, prs_merged: 4, prs_closed: 1,
  merge_rate_pct: 80, median_lead_time_ms: 7_200_000, ...o,
})

export function makeDashboard(over: Partial<DashboardResponse> = {}): DashboardResponse {
  return {
    from: iso(Date.now() - 7 * 86_400_000), to: iso(Date.now()), tz: 'UTC', lanes: [makeLane()], total_lanes: 1, truncated: false,
    kpis: { live: { running: 1, queued: 2, waiting: 3 }, current: win(), previous: win({ finished: 5, cost_usd: 25, success_pct: 70, merge_rate_pct: 90, median_lead_time_ms: 3_600_000 }) },
    series: [
      { date: '2026-03-01', succeeded: 2, failed: 0, cancelled: 0, other: 0, cost_usd: 3 },
      { date: '2026-03-02', succeeded: 3, failed: 1, cancelled: 0, other: 0, cost_usd: 5 },
    ],
    breakdowns: {
      by_role: [
        { key: 'coder', label: 'coder', count: 4, cost_usd: 6, duration_ms: 3_600_000 },
        { key: 'planner', label: 'planner', count: 4, cost_usd: 2, duration_ms: 600_000 },
      ],
      by_repo: [{ key: 'widgets', label: 'Widgets', count: 8, cost_usd: 8, duration_ms: 4_200_000 }],
      by_board: [{ key: 'widgets:default', label: 'Widgets / Development', count: 8, cost_usd: 8, duration_ms: 4_200_000 }],
      failure_reasons: [{ reason: 'retries_exhausted', count: 3 }, { reason: 'step_error', count: 1 }],
      reviewers: [
        { node_name: 'Code review', sessions: 10, cost_usd: 4, blocking: 3, should_fix: 2, nice_to_have: 5, accepted: 4, raised: 10, resolution_rate: 0.4, cost_per_accepted: 1, rounds: 10, rounds_changes: 3, changes_share: 0.3 },
        { node_name: 'Docs review', sessions: 8, cost_usd: 0.8, blocking: 0, should_fix: 0, nice_to_have: 1, accepted: 0, raised: 1, resolution_rate: 0, cost_per_accepted: null, rounds: 8, rounds_changes: 0, changes_share: 0 },
      ],
      attention: [
        { repo: 'widgets', repo_name: 'Widgets', ticket: '12', seq: 1, issue_number: 12, title: 'Paginate the table', status: 'failed', reason: 'retries_exhausted', at: iso(Date.now() - 2 * 3_600_000) },
      ],
    },
    ...over,
  }
}

export function makeStage(over: Partial<MergeStageRecord> = {}): MergeStageRecord {
  const t = Date.now() - 2 * 3_600_000
  return {
    n: 1, status: 'succeeded', pr: 7, head: 'abc1234', category: null, detail: 'Merged.', cost_usd: 0.08,
    tokens: { input: 100, output: 50, cache_read: 0, cache_write: 0 }, started_at: iso(t), finished_at: iso(t + 1_200_000), run_seq: 1,
    resolve_dirs: ['merge/resolve-1'],
    steps: [
      { name: 'Rebase', status: 'succeeded', detail: 'Rebased onto main.', started_at: iso(t), finished_at: iso(t + 120_000) },
      { name: 'Resolve conflict (Coder)', status: 'succeeded', detail: 'Round 1 resolved 1 file(s).', started_at: iso(t + 30_000), finished_at: iso(t + 100_000) },
      { name: 'Tests', status: 'succeeded', detail: '36 test file(s) passed.', started_at: iso(t + 120_000), finished_at: iso(t + 300_000) },
      { name: 'Push', status: 'succeeded', detail: 'Pushed abc1234.', started_at: iso(t + 300_000), finished_at: iso(t + 320_000) },
      { name: 'Checks', status: 'succeeded', detail: 'The checks passed.', started_at: iso(t + 320_000), finished_at: iso(t + 1_190_000) },
      { name: 'Merge', status: 'succeeded', detail: 'Merged PR #7.', started_at: iso(t + 1_190_000), finished_at: iso(t + 1_200_000) },
    ], ...over,
  }
}

export function makeTipGroups(): DashTipGroup[] {
  const run = { repo: 'widgets', repo_name: 'Widgets', title: null, why: 'concurrency in 6 files', ci_failures: 1, review_rounds: 2, cost_usd: 2, outcome: 'merged' }
  return [
    { key: 'tip_opus_ran_sonnet', label: 'tip opus, ran sonnet', count: 2, avg_coder_rounds: 2.5, avg_ci_failures: 1, avg_review_rounds: 2, avg_cost_usd: 3,
      runs: [{ ...run, ticket: '12', seq: 1, tip: 'opus · high', ran: 'sonnet · medium', coder_rounds: 3 }, { ...run, ticket: '13', seq: 1, tip: 'opus · high', ran: 'sonnet · medium', coder_rounds: 2 }] },
    { key: 'matched', label: 'tip matched', count: 1, avg_coder_rounds: 1, avg_ci_failures: 0, avg_review_rounds: 1, avg_cost_usd: null,
      runs: [{ ...run, ticket: '14', seq: 2, tip: 'sonnet · low', ran: 'sonnet · low', coder_rounds: 1 }] },
  ]
}

/** #1308: a made-up effort comparison: hard on high (enough runs), hard on medium (older runs, default effort) and easy */
export function makeEffortComparison(over: Partial<DashEffortComparison> = {}): DashEffortComparison {
  const base = { default_effort_runs: 0, enough: true, one_round_share: 0.5, avg_coder_rounds: 1.6, median_coder_cost_usd: 0.9, median_run_cost_usd: 2.4, median_coder_ms: 540000, median_run_ms: 1500000, failed_share: 0.1 }
  return {
    groups: [
      { ...base, key: 'hard_high', label: 'Hard, on high', runs: 24, one_round_share: 0.5 },
      { ...base, key: 'hard_medium', label: 'Hard, on medium', runs: 30, default_effort_runs: 12, one_round_share: 0.25, avg_coder_rounds: 2.3 },
      { ...base, key: 'easy', label: 'Easy', runs: 8, enough: false, one_round_share: 0.75 },
    ],
    owner_excluded: 2, difference: 'more_than_chance', difference_points: 25, ...over,
  }
}

/** #1350: a made-up model comparison: Opus by the tip (enough runs) against Sonnet (too few) */
export function makeModelComparison(over: Partial<DashModelComparison> = {}): DashModelComparison {
  const base = { enough: true, one_round_share: 0.6, avg_coder_rounds: 1.5, median_coder_cost_usd: 1.8, median_run_cost_usd: 4.2, median_run_ms: 1800000 }
  return {
    groups: [
      { ...base, key: 'opus', label: 'Opus by the tip', runs: 12 },
      { ...base, key: 'sonnet', label: 'Stays on Sonnet', runs: 6, enough: false, one_round_share: 0.33, avg_coder_rounds: 2.5, median_coder_cost_usd: 1.1 },
    ],
    owner_excluded: 2, enough: false, ...over,
  }
}

/** #1382: a made-up Planner comparison: both groups with enough runs; the stronger Planner costs more and saves more */
export function makePlannerComparison(over: Partial<DashPlannerComparison> = {}): DashPlannerComparison {
  const base: DashPlannerGroup = {
    key: 'boosted', label: 'Stronger Planner', runs: 24, enough: true, one_round_share: 0.6, avg_coder_rounds: 1.5, failed_share: 0.1,
    avg_planner_cost_usd: 1.4, median_planner_cost_usd: 1.3, avg_rework_cost_usd: 0.4, median_rework_cost_usd: 0.2, avg_run_cost_usd: 3.1, median_run_cost_usd: 2.9,
    median_run_ms: 1800000, drift_runs: 20, median_drift: 0.1, drift_over_share: 0.15,
  }
  const stays: DashPlannerGroup = {
    ...base, key: 'stays', label: 'Stays', runs: 26, one_round_share: 0.4, avg_coder_rounds: 2.2, failed_share: 0.2,
    avg_planner_cost_usd: 0.7, median_planner_cost_usd: 0.7, avg_rework_cost_usd: 1.3, median_rework_cost_usd: 0.9, avg_run_cost_usd: 3.6, median_run_cost_usd: 3.2,
    drift_runs: 22, median_drift: 0.25, drift_over_share: 0.4,
  }
  return {
    groups: [base, stays],
    sizes: [{ key: '1-3', groups: [{ ...base, runs: 9 }, { ...stays, runs: 11 }] }, { key: '9+', groups: [{ ...base, runs: 3, enough: false }, { ...stays, runs: 2, enough: false }] }],
    own_excluded: 2, difference: 'more_than_chance', difference_points: 20, extra_plan_cost_usd: 0.7, rework_saved_usd: 0.9, ...over,
  }
}

/** The audit's two lanes: a run shorter than 44 px with a merge right after it (#1502). `alpha:77` also has two merges in a
 * row and a run after them, in the middle of the 7-day view; `alpha:78` sits at the right edge. */
export function makeShortRunLanes(now: number): DashLane[] {
  const MIN = 60_000
  const run = (seq: number, start: number, mins: number) => makeRun({
    seq, started_at: iso(start), created_at: iso(start), finished_at: iso(start + mins * MIN), duration_ms: mins * MIN,
    steps: [{ id: '02-coder', role: 'coder', node_type: 'agent', status: 'succeeded', started_at: iso(start), finished_at: iso(start + mins * MIN) }],
  })
  const stage = (n: number, runSeq: number, start: number, mins: number, status: MergeStageRecord['status']) => makeStage({
    n, run_seq: runSeq, status, started_at: iso(start), finished_at: iso(start + mins * MIN),
    steps: [{ name: 'Tests', status: status === 'failed' ? 'failed' : 'succeeded', detail: 'Phone audit.', started_at: iso(start), finished_at: iso(start + mins * MIN) }],
  })
  const lane = (n: number, over: Partial<DashLane>) => makeLane({ key: `alpha:${n}`, repo: 'alpha', repo_name: 'Alpha', issue_number: n, title: `Short run ${n}`, running: false, ...over })
  const t = now - 36 * 3_600_000
  const e = now - 30 * MIN
  return [
    lane(77, {
      runs: [run(1, t, 5), run(2, t + 31 * MIN, 5)],
      stages: [stage(1, 1, t + 6 * MIN, 10, 'failed'), stage(2, 1, t + 21 * MIN, 5, 'succeeded')],
    }),
    lane(78, { runs: [run(1, e - 10 * MIN, 10)], stages: [stage(1, 1, e - 9 * MIN, 8, 'succeeded')] }),
  ]
}
