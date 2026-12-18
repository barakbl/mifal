import type { Effort } from './workflow'

// ---- skills library (docs/skills.md)
export type SkillSourceKind = 'github' | 'local' | 'hub' | 'builtin'
export type SkillDoes = 'asks questions' | 'edits files' | 'runs scripts' | 'uses the network' | 'reads the repo'
export const SKILL_DOES: readonly SkillDoes[] = ['asks questions', 'edits files', 'runs scripts', 'uses the network', 'reads the repo']
export const SKILL_LABEL_MAX = 20
export interface Skill {
  id: string; name: string; source_kind: SkillSourceKind
  /** github: repo, path, ref; local: path; built-in: empty */
  source: Record<string, string>
  label: string; icon: string; purpose: string; when_to_use: string
  does: string[]; risks: string[]
  model: string | null; effort: Effort | null; budget_usd: number; allowed_tools: string[]; priority: number
  builtin: boolean; current_version: number; pin: string | null
  /** on in at least one place (a rule with state on) */
  active: boolean
  /** the enable review: when and for which version `allowed_tools` was approved (null = never) */
  approved_at: string | null; approved_version: number | null
  created_at: string; updated_at: string
}
export interface SkillFile { path: string; size: number }
export interface SkillVersion {
  version: number; pin: string; imported_at: string
  /** the version chats run (the enable review was saved for it) / the newest or rolled-back-to one */
  approved?: boolean; current?: boolean
}
export interface SkillDetail extends Skill { files: SkillFile[]; skill_md: string; versions: SkillVersion[] }
export interface SkillSource {
  kind: 'github' | 'local' | 'hub'
  url?: string | null; repo?: string | null; path?: string; ref?: string | null
}
export interface SkillHubResult { slug: string; name: string; description: string; version: string; author: string; source_name: string; installs: number }
export interface SkillHubSearch { results: SkillHubResult[]; has_more: boolean }
export interface SkillCandidate { path: string; name: string; description: string; already_imported: string | null; origin: string }
export interface SkillImportPreview { candidates: SkillCandidate[]; ref: string | null; sha: string | null; notes: string[] }
export interface SkillImportRequest { source: SkillSource; picks: string[] }
export interface SkillImportResult { imported: Skill[]; unchanged: Skill[]; failed: { path: string; error: string }[] }
export interface UpdateSkillRequest {
  label?: string; icon?: string; purpose?: string; when_to_use?: string; does?: SkillDoes[]; risks?: string[]
  priority?: number; model?: string | null; effort?: Effort | null; budget_usd?: number
}

// ---- skill updates, usage (docs/skills.md)
export interface SkillUpdateStatus {
  skill_id: string
  status: 'up_to_date' | 'available' | 'error' | 'unsupported'
  latest_pin: string | null; error: string | null
}
export interface SkillFileDiff {
  path: string; status: 'added' | 'removed' | 'changed'; binary: boolean
  old: string | null; new: string | null; truncated: boolean
}
export interface SkillUpdatePreview {
  skill_id: string; from_version: number; pin: string; files: SkillFileDiff[]
  purpose: string; when_to_use: string; does: string[]; risks: string[]
  /** risk flags the current version does not have */
  new_risks: string[]
}
export interface SkillUsageBucket { key: string; uses: number; cost_usd: number }
export interface SkillUsageItem {
  skill_id: string; label: string; uses: number; last_used: string | null; cost_usd: number
  avg_cost_usd: number | null; tokens: number; by_repo: SkillUsageBucket[]; by_chat_type: SkillUsageBucket[]
}
export interface SkillUsageReport { days: number; since: string; uses: number; cost_usd: number; skills: SkillUsageItem[] }
export const SKILL_USAGE_RANGES = [7, 30, 90] as const
export const MAX_SKILL_BUDGET_USD = 5

// ---- skill scopes (docs/skills.md)
export const SKILL_CHAT_TYPES = ['run', 'ticket', 'workflow', 'telegram', 'followups'] as const
export type SkillChatType = (typeof SKILL_CHAT_TYPES)[number]
/** the fixed list of extra tools a skill can ask for; ReadRepo = read-only repo, ReadBrain = the repo's brain notes */
export const SKILL_EXTRA_TOOLS = ['WebSearch', 'WebFetch', 'ReadRepo', 'ReadBrain'] as const
export type SkillExtraTool = (typeof SKILL_EXTRA_TOOLS)[number]
export type SkillScope = 'global' | 'repo' | 'chat'
export type SkillRuleState = 'on' | 'off'
export interface SkillRule { scope: SkillScope; repo: string | null; chat_type: SkillChatType | null; state: SkillRuleState }
export interface SkillRuleEntry extends SkillRule { skill_id: string }
export interface PutSkillRulesRequest { rules: SkillRule[] }
export interface ApproveSkillRequest { allowed_tools: SkillExtraTool[]; version: number }
export interface ActiveSkill { skill: Skill; rule: SkillRule }
