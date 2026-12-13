// #714: what each agent step was given (docs/context.md). Mirrors server/src/mifal/schemas/context.py.

export type ContextOrigin = 'repo' | 'mifal' | 'personal'
export type HiddenKind = 'tool' | 'mcp_server' | 'skill' | 'command' | 'plugin' | 'agent' | 'file' | 'preset'

export interface PromptSection {
  id: string
  title: string
  /** a file path, a note id or "runtime" */
  source: string
  chars: number
  /** estimated: see `ContextReport.estimate` */
  tokens: number
  cut: boolean
}

export interface HiddenItem {
  kind: HiddenKind
  name: string
  origin: ContextOrigin
  detail: string
}

export interface TurnContext {
  turn: number
  input: number
  cache_read: number
  cache_write: number
  output: number
  /** input + cache read + cache write */
  context: number
  compaction: boolean
  seq: number | null
}

export interface ToolWeight {
  tool: string
  label: string
  tokens: number
  seq: number | null
  tool_use_id: string | null
  /** the trace entry's id (`tr:<id>`) */
  entry_id: string | null
}

export interface ContextWarning {
  code: 'prompt_large' | 'section_growth' | 'personal_setup'
  message: string
  section: string | null
}

export interface ContextReport {
  version: number
  created_at: string
  role: string
  node_name: string
  estimate: string
  prompt_chars: number
  prompt_tokens: number
  first_turn_tokens: number | null
  overhead_tokens: number | null
  model: string | null
  preset: string
  tool_count: number
  sections: PromptSection[]
  hidden: HiddenItem[]
  turns: TurnContext[]
  heaviest: ToolWeight[]
  start_tokens: number
  peak_tokens: number
  warnings: ContextWarning[]
}

export interface RunContextStep {
  step_id: string
  node_name: string
  role: string
  start_tokens: number
  peak_tokens: number
  warnings: ContextWarning[]
}

export interface RunContext {
  steps: RunContextStep[]
  largest: string | null
  warnings: number
}

export interface RoleContextStats {
  role: string
  steps: number
  median_start: number
  median_peak: number
}

export interface SectionHistory {
  role: string
  id: string
  title: string
  median: number
  points: { day: string; tokens: number }[]
}

export interface RepoContextStats {
  days: number
  warn_prompt_tokens: number
  roles: RoleContextStats[]
  sections: SectionHistory[]
}
