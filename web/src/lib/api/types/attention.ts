// Attention list (#238, docs/attention.md): everything that waits for the owner
export type AttentionKind =
  | 'question' | 'environment' | 'merge_failed' | 'run_failed' | 'needs_review' | 'brain' | 'prod' | 'setup' | 'base_red' | 'usage_limit'
export type AttentionAction =
  | 'answer' | 'fix_environment' | 'retry_merge' | 'retry_run' | 'mark_reviewed' | 'approve_brain' | 'fix_deploy'
  | 'fix_setup' | 'rerun_base' | 'open_board' | 'wait'

export interface AttentionItem {
  /** stable while the cause lasts; a new cause is a new id */
  id: string
  kind: AttentionKind
  repo: string
  repo_name: string
  workflow: string | null
  issue_number: number | null
  title: string
  run_seq: number | null
  /** when it started to need the owner */
  since: string | null
  summary: string
  action: AttentionAction
  /** the route in the app */
  link: string
}

export interface AttentionCounts {
  total: number
  by_kind: Partial<Record<AttentionKind, number>>
  by_repo: Record<string, number>
}

export interface AttentionList {
  items: AttentionItem[]
  counts: AttentionCounts
}
