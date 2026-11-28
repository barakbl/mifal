import type { Skill, SkillChatType, SkillRule, SkillRuleEntry, SkillRuleState } from '@/lib/api/types'

export type CellValue = SkillRuleState | 'inherit'

export interface Place { repo: string | null; chat: SkillChatType | null }

export function samePlace(r: SkillRule, p: Place): boolean {
  return r.repo === p.repo && r.chat_type === p.chat
}

/** The rule set exactly at this place (null = inherit). */
export function ruleAt(rules: SkillRuleEntry[], skillId: string, p: Place): SkillRuleEntry | null {
  return rules.find((r) => r.skill_id === skillId && samePlace(r, p)) ?? null
}

/** Mirrors the server: the most specific rule wins (chat type, then repo, then global); no rule is off. */
export function resolveState(rules: SkillRuleEntry[], skillId: string, p: Place): { state: SkillRuleState; source: SkillRuleEntry | null } {
  const mine = rules.filter((r) => r.skill_id === skillId)
  const source =
    (p.repo && p.chat ? mine.find((r) => r.scope === 'chat' && r.repo === p.repo && r.chat_type === p.chat) : undefined) ??
    (p.repo ? mine.find((r) => r.scope === 'repo' && r.repo === p.repo) : undefined) ??
    (p.chat ? mine.find((r) => r.scope === 'global' && r.chat_type === p.chat) : undefined) ??
    mine.find((r) => r.scope === 'global' && !r.chat_type) ??
    null
  return { state: source?.state ?? 'off', source }
}

export function placeText(r: Pick<SkillRule, 'scope' | 'repo' | 'chat_type'>): string {
  if (r.scope === 'global') return r.chat_type ? `for ${r.chat_type} chats in every repo` : 'globally'
  if (r.scope === 'repo') return `for repo ${r.repo}`
  return `for ${r.chat_type} chats in ${r.repo}`
}

/** The tooltip of a cell: the resulting state and the rule that set it. */
export function describeRule(state: SkillRuleState, source: SkillRuleEntry | null): string {
  const s = state === 'on' ? 'On' : 'Off'
  return source ? `${s}: set ${placeText(source)}` : `${s}: no rule anywhere`
}

/** The skill's full rule list with the rule at `p` replaced (or removed for inherit). */
export function withRule(rules: SkillRuleEntry[], skillId: string, p: Place, value: CellValue): SkillRule[] {
  const kept = rules.filter((r) => r.skill_id === skillId && !samePlace(r, p))
  const next: SkillRule[] = kept.map(({ scope, repo, chat_type, state }) => ({ scope, repo, chat_type, state }))
  if (value !== 'inherit') {
    next.push({ scope: p.chat ? 'chat' : p.repo ? 'repo' : 'global', repo: p.repo, chat_type: p.chat, state: value })
  }
  return next
}

/** True until the enable review was saved for the skill's current version. */
export function needsReview(s: Pick<Skill, 'approved_at' | 'approved_version' | 'current_version'>): boolean {
  return s.approved_at == null || s.approved_version !== s.current_version
}
