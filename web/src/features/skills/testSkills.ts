import type { ActiveSkill, Skill } from '@/lib/api/types'

/** A skill of the active list, for tests. */
export function activeSkill(id: string, label = id, over: Partial<Skill> = {}): ActiveSkill {
  return {
    skill: {
      id, name: id, source_kind: 'local', source: {}, label, icon: 'sparkles', purpose: `${label} purpose`, when_to_use: '',
      does: [], risks: [], model: null, effort: null, budget_usd: 0.5, allowed_tools: [], priority: 0, builtin: false,
      current_version: 1, pin: 'p', active: true, approved_at: '2026-11-01T00:00:00Z', approved_version: 1,
      created_at: '2026-11-01T00:00:00Z', updated_at: '2026-11-01T00:00:00Z', ...over,
    },
    rule: { scope: 'global', repo: null, chat_type: null, state: 'on' },
  }
}

export const GRILL = activeSkill('grill-me', 'Grill me', { builtin: true, icon: 'flame', current_version: 0 })
