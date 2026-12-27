import type { RiskLevel } from './review'
import type { TokenUsage } from './runs'

export type MergeMethod = 'merge' | 'squash' | 'rebase'
export type MergeRule = 'auto' | 'review'
export interface BaseHealth {
  sha: string
  short_sha: string
  branch: string
  state: 'green' | 'running' | 'red' | 'none'
  paused: boolean
  overridden: boolean
  checks_failed: string[]
  run_id: number | null
  run_url: string
  failed_tests?: string[]
  /** why merging goes on although the base is red (every failing test is known flaky) */
  note?: string
  /** red, its run complete and no rerun is coming */
  settled?: boolean
  /** when the snapshot was read (ISO, UTC); absent from an older server */
  checked_at?: string
}

export type MergeOutcomeKind =
  | 'merged' | 'needs_review' | 'conflict' | 'resolving' | 'checks' | 'pending' | 'blocked' | 'behind' | 'draft' | 'unknown' | 'error' | 'merging' | 'merge_failed' | 'sha_mismatch' | 'train' | 'base_red'
export interface MergeRules {
  method: MergeMethod
  levels: Record<RiskLevel, MergeRule>
  /** GitHub logins whose issues may auto-merge; everyone else's need a review mark. Empty = nothing auto-merges */
  auto_authors: string[]
  /** no longer read: the merge stage always waits for the required GitHub checks */
  wait_for_checks?: boolean
  /** a red CI check: rerun the failed jobs once per head and send a failing test the PR touches back to the Coder (default on) */
  auto_ci_recovery?: boolean
  /** merge only a PR whose head contains the current base, checked with local git; a branch that is behind is rebased first (default on) */
  require_up_to_date?: boolean
  /** the merge stage's ceiling when it waits for the GitHub checks, in minutes (5-240, default 60) */
  checks_max_wait_min?: number
  /** checks that must be present and green on the head before a merge (default: test) */
  required_checks?: string[]
  /** seconds a PR may add to the suite's test time before it gets a warning (1-3600, default 20) */
  test_time_budget_s?: number
  /** reruns of the failed jobs of one red base commit, once its run has completed (0-3, default 2) */
  base_rerun_limit?: number
}
export interface MergeOutcome {
  number: number
  pr: number
  outcome: MergeOutcomeKind
  detail: string
}
export interface MergeRunResult {
  workflow: string
  outcomes: MergeOutcome[]
}

export interface MergeStageStep {
  name: string
  status: 'running' | 'succeeded' | 'failed' | 'skipped'
  detail: string
  started_at: string | null
  /** null while the step runs */
  finished_at: string | null
}

/** One merge stage of a task (`merge/stages/<n>.json`, docs/merge-stage.md). */
export interface MergeStageRecord {
  n: number
  status: 'running' | 'succeeded' | 'failed'
  /** timed out with the checks still running: shown as Waiting for CI, not Merge failed */
  waiting?: boolean
  pr: number
  head: string
  category: string | null
  detail: string
  /** the one-line summary of a failed stage */
  summary?: string | null
  cost_usd: number
  tokens: TokenUsage
  started_at: string | null
  finished_at: string | null
  /** the run whose PR the stage merges */
  run_seq: number | null
  steps: MergeStageStep[]
  /** `merge/resolve-<k>`: the Coder's conflict rounds, relative to the ticket directory */
  resolve_dirs: string[]
  /** what the CI run showed when the checks failed */
  ci?: MergeStageCi | null
  /** the test time the PR adds, when it is over the budget or has a new slow test */
  test_time?: MergeStageTestTime | null
  /** changed tests that failed the PR's stability job (repeated runs without the retry) */
  stability?: MergeStageStability | null
}

export interface MergeStageStability {
  tests: string[]
  runs: number
}

export interface MergeStageTestTime {
  added_s: number
  budget_s: number
  /** new tests over 5 s */
  slow: string[]
}

export interface MergeStageCi {
  /** tests that failed even after the in-job retry */
  test_ids: string[]
  job: string
  run_url: string
  /** at most 2 KB */
  excerpt: string
  /** "reran the failed jobs (1 of 1)", "sent back to the Coder", "failed on tests this PR does not touch" */
  triage: string
}

export type FlakyState = 'active' | 'quarantined' | 'unproven' | 'dormant' | 'fixed'
export interface FlakyOccurrence {
  pr: number | null
  head: string
  run_url: string
  date: string
  /** CI: retry | rerun | quarantine-job. Local: check (a test check on this machine) | repair (a Repair step's flake verdict). */
  source: string
  both_attempts_failed: boolean
  /** Local sources: the run (`<ticket>/<seq>`) and the step. */
  run?: string
  step?: string
  /** The failure text of the failed attempt (at most 4,000 characters); empty when none was kept. */
  excerpt?: string
  /** A timeout recorded while 3 or more runs executed checks: shown, not counted towards a fix ticket. */
  load?: boolean
  /** The MIFAL_TEST_SEED the test failed with, when it is known (`MIFAL_TEST_SEED=N` replays it). */
  seed?: number | null
}
/** One row of the flaky-test registry (docs/flaky-tests.md). */
export interface FlakyTest {
  test_id: string
  state: FlakyState
  count: number
  /** Distinct runs (CI: heads) within 7 days that count towards a fix ticket. */
  runs: number
  /** Distinct runs within 7 days seen only under load (not counted). */
  load_runs: number
  first_seen: string
  last_seen: string
  quarantined_at: string | null
  days_quarantined: number | null
  overdue: boolean
  fix_ticket: number | null
  /** The older fix ticket whose fix was not proven, when the test failed again. */
  prior_ticket?: number | null
  /** When the fix merged; an unproven row becomes fixed 14 quiet days later. */
  fixed_at?: string | null
  quarantine_passes: number
  /** What made the test flaky, from the last merged fix (absent or empty when none was given). */
  cause?: string
  occurrences: FlakyOccurrence[]
}

export type RiskMode = 'off' | 'observe' | 'enforce'
export interface RiskPathRule { glob: string; level: RiskLevel }
/** a repo's rules for the risk from the diff (Repo Settings → Merge) */
export interface RiskRules { mode: RiskMode; paths: RiskPathRule[]; medium_lines: number; high_lines: number }
export interface RiskReason { kind: 'rule' | 'size' | 'flag'; level: RiskLevel; text: string }
export interface RiskPreviewItem {
  number: number; pr: number | null; title: string; merged_at: string | null
  planner_level: RiskLevel | null; diff_level: RiskLevel | null; reasons: RiskReason[]
  effective_level: RiskLevel; would_wait: boolean
  /** stored = the run kept the diff facts; github = read now; missing = no facts yet */
  source: 'stored' | 'github' | 'missing'
}
export interface RiskPreview { items: RiskPreviewItem[]; total: number; would_wait: number; missing: number; days: number }

export interface TestTimePoint {
  sha: string
  short_sha: string
  at: string
  seconds: number
}
export interface TestTimeFile {
  file: string
  seconds: number
  /** growth against the commit a week earlier; only in `growth` */
  delta_s: number | null
}
export interface TestTimeCheck {
  name: string
  duration_s: number
  timeout_s: number
}
/** The Test time panel of the Logs page (docs/ci.md): empty lists mean no CI data yet. */
export interface TestTime {
  totals: TestTimePoint[]
  slowest: TestTimeFile[]
  growth: TestTimeFile[]
  check: TestTimeCheck | null
}

/** The proof that the fix of a flaky test works; `tried` says what was run when it was not. */
export interface FixProof {
  state: 'proven' | 'not_proven'
  tests: string[]
  how?: 'seed' | 'chaos' | 'changed_test' | null
  proof_test?: string
  seed?: number | null
  tried: string[]
  reason?: string
  seconds?: number
  tree?: string
  round_step?: string
}
