import type { PrRef, RunRef } from './runs'
import type { NodeType } from './workflow'

// Phase 6: repo knowledge, verified checks, environment repair (docs/repo-knowledge.md)
// =============================================================================================

/** 'ci' is the GitHub CI step (#393): it waits for GitHub's checks and has no command in the repo profile */
export type CheckKind = 'test' | 'lint' | 'typecheck' | 'build' | 'ci' | 'contract' | 'net' | 'net_first'
/** the kinds that run a command of the repo's profile */
export const CHECK_KINDS: CheckKind[] = ['test', 'lint', 'typecheck', 'build']
export type StepNodeType = NodeType | 'repair' | 'findings_check'
/** synthetic target of setup (install) problems */
export const SETUP_TARGET = '__setup__'
export type FailureCategory = 'code' | 'environment'
export type StepFailureCategory = 'code' | 'environment' | 'preexisting'
export type CheckSource = 'profile' | 'generic' | 'pinned'
export type CommandStatus = 'pass' | 'fail' | 'error' | 'skipped' | 'unverified'
export type ProfileStatus = 'verified' | 'partial' | 'failed' | 'unverified'
export type KnowledgeDestination = 'claude_md' | 'memory'
export type MemoryType = 'project' | 'reference' | 'feedback'
export const CLAUDE_MD_SECTIONS = ['Commands', 'Testing', 'Setup', 'Layout', 'Conventions', 'Gotchas', 'Notes'] as const

export interface LearningDraft {
  title: string
  body_md: string
  destination: KnowledgeDestination
  section: string | null
  memory_type: MemoryType
  description: string
}
export interface EnvVarNote {
  name: string
  purpose: string
  required_for: ('install' | CheckKind | 'agents')[]
  secret: boolean
}
export interface VerifiedCommand {
  kind: 'install' | CheckKind
  command: string
  status: CommandStatus
  exit_code: number | null
  duration_ms: number | null
  output_tail: string
  /** .mifal/checks/<path>; null for install */
  check_path: string | null
  confidence: 'high' | 'medium' | 'low'
  note: string
  /** what the per-part check script reported for each part when it was verified */
  parts_result?: PartResult[]
}
export interface PartResult { part: string; language: string; status: 'pass' | 'fail' | 'skipped'; findings: number; files: number }
export type PartSource = 'repo' | 'baseline' | 'none'
/** What one kind of check does for one part of the repo (a folder with its own manifest, or loose scripts). */
export interface PartCommand {
  part: string
  language: string
  kind: 'lint' | 'typecheck' | 'test'
  command: string
  confidence: 'high' | 'medium' | 'low'
  source: PartSource
  note: string
}
export interface CoverageNotice { id: string; notes: string[]; dismissed: boolean }
/** A check script the owner edited: the new generated text waits for them to accept. */
export interface PendingCheckUpdate { id: string; path: string; kind: string; new_text_path: string; diff: string }
export interface RepoProfile {
  schema_version: 1
  status: ProfileStatus
  /** null = bootstrapped from existing scripts, never verified */
  verified_at: string | null
  base_branch: string | null
  base_sha: string | null
  setup_files: string[]
  setup_fingerprint: string
  install: VerifiedCommand | null
  commands: Partial<Record<CheckKind, VerifiedCommand>>
  env: EnvVarNote[]
  explore_run: RunRef | null
  /** a setup change that needed no re-verify (CI flags or lockfile versions only), until the next verify */
  setup_note: string
  setup_note_at: string | null
  /** part x kind coverage, `source` repo | baseline | none (#797); empty for a profile from before */
  parts?: PartCommand[]
  coverage_notice?: CoverageNotice | null
  pending_check_updates?: PendingCheckUpdate[]
}
export interface RepoProfileView {
  profile: RepoProfile | null
  /** setup files changed on the base branch since the profile was verified */
  stale: boolean
  checked_at: string | null
  /** an explore run is queued or running */
  verifying: boolean
  explore_run: RunRef | null
}
export interface ExploreRequest { mode: 'full' | 'verify' }
export interface SetupRecord {
  status: 'running' | 'pass' | 'fail' | 'skipped'
  command: string
  exit_code: number | null
  started_at: string | null
  duration_ms: number | null
  /** relative to the run folder ("setup.log"); served via GET …/runs/{t}/{s}/setup.log */
  log: string | null
  summary: string
}
export interface BaselineRef {
  base_sha: string
  status: 'pass' | 'fail' | 'unavailable'
  summary: string
  category: FailureCategory | null
  /** the base's failing test ids, when known (#242) */
  failed_tests?: string[] | null
  /** #472: the answer came from the local baseline run or from main's finished CI; the baseline was stopped at its time limit */
  source?: 'local' | 'ci'
  timed_out?: boolean
}
export type RepairFix = 'check_command' | 'install_command' | 'env_vars' | 'code' | 'none'
export interface RepairOutput {
  diagnosis_md: string
  cause: 'environment' | 'check_script' | 'setup' | 'code' | 'unknown'
  fix: RepairFix
  command: string | null
  env_needed: string[]
  verified: boolean
  learnings: LearningDraft[]
}
export interface RepairRecord {
  target: string
  output: RepairOutput | null
  applied: boolean
  applied_summary: string
  check_path: string | null
}
export interface RetroRecord {
  status: 'running' | 'succeeded' | 'failed' | 'skipped'
  cost_usd: number
  items: string[]
  error: string | null
  error_kind?: 'transient' | 'other' | null
  attempts?: number
  finished_at: string | null
}
export interface KnowledgePrResult { pr: PrRef; items: string[] }
export interface EnvCandidate {
  name: string
  in_dotenv: boolean
  in_environ: boolean
  allowed: boolean
  suggested: boolean
  purpose: string
  secret: boolean
}
