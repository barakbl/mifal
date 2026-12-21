import type { FailureCategory } from './knowledge'

export interface AgentSummary {
  file: string // "agent-planner.md"
  name: string // from frontmatter `name`, fallback: derived from filename
  description: string
  model: string | null // frontmatter default model
  /** phase 2: frontmatter `role` (planner | coder | reviewer | explorer); null = inferred */
  role?: string | null
}
export interface AgentDetail extends AgentSummary {
  content: string // full markdown incl. frontmatter
  /** #1287: the owner edited a built-in agent's file and a different built-in version exists */
  newer_builtin?: boolean
}

export interface CheckSummary {
  id: number
  path: string // relative to .mifal/checks, e.g. "run-tests.sh"
  name: string // filename stem, e.g. "run-tests"
  missing: boolean // registered in DB but file no longer on disk
  created_at: string
}
export interface CheckDetail extends CheckSummary {
  content: string | null // null when missing
}

/** The JSON a check script prints on stdout (runtime phase; defined now). */
export interface CheckResult {
  status: 'pass' | 'fail'
  summary: string
  details: Record<string, unknown>
  /** phase 6: a script may say why it failed */
  category?: FailureCategory | null
}

export interface ApiError {
  detail: string
}

export interface ValidationIssue {
  severity: 'error' | 'warning'
  code: string
  message: string
  node_id: string | null
  edge_id: string | null
}
/** 422 body of PUT …/workflows/{id}/active and of publish with `activate` */
export interface ActivationError { detail: string; issues: ValidationIssue[] }

export interface DoctorCheck {
  id: string // "git" | "repo" | "gh" | "gh_auth" | "sdk" | "claude_auth" | "workflow"
  label: string
  status: 'ok' | 'warn' | 'error'
  detail: string
  fix: string | null
}
export interface DoctorReport { checks: DoctorCheck[]; ok: boolean }
