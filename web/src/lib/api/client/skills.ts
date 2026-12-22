import type {
  ActiveSkill,
  ApproveSkillRequest,
  Skill,
  SkillChatType,
  SkillDetail,
  SkillHubSearch,
  SkillImportPreview,
  SkillImportRequest,
  SkillImportResult,
  SkillRule,
  SkillRuleEntry,
  SkillSource,
  SkillUpdatePreview,
  SkillUpdateStatus,
  SkillUsageReport,
  UpdateSkillRequest,
} from '../types'
import { enc, req } from './http'

export const skillsApi = {
  listSkills: () => req<Skill[]>('GET', '/api/skills'),
  getSkill: (id: string) => req<SkillDetail>('GET', `/api/skills/${enc(id)}`),
  previewSkillImport: (body: SkillSource) => req<SkillImportPreview>('POST', '/api/skills/import/preview', body),
  searchHubSkills: (q: string) => req<SkillHubSearch>('GET', `/api/skills/hub/search?q=${encodeURIComponent(q)}`),
  importSkills: (body: SkillImportRequest) => req<SkillImportResult>('POST', '/api/skills/import', body),
  updateSkill: (id: string, body: UpdateSkillRequest) => req<Skill>('PATCH', `/api/skills/${enc(id)}`, body),
  deleteSkill: (id: string) => req<void>('DELETE', `/api/skills/${enc(id)}`),
  listSkillRules: () => req<SkillRuleEntry[]>('GET', '/api/skills/rules'),
  putSkillRules: (id: string, rules: SkillRule[]) => req<SkillRuleEntry[]>('PUT', `/api/skills/${enc(id)}/rules`, { rules }),
  activeSkills: (repo: string, chat: SkillChatType) => req<ActiveSkill[]>('GET', `/api/skills/active?repo=${enc(repo)}&chat=${enc(chat)}`),
  approveSkill: (id: string, body: ApproveSkillRequest) => req<Skill>('POST', `/api/skills/${enc(id)}/approve`, body),
  /** the person's button: compare skills (all, or `ids`) with their sources; stores nothing */
  checkSkillUpdates: (ids?: string[]) => req<SkillUpdateStatus[]>('POST', '/api/skills/updates/check', { ids: ids ?? null }),
  previewSkillUpdate: (id: string) => req<SkillUpdatePreview>('POST', `/api/skills/${enc(id)}/update/preview`),
  applySkillUpdate: (id: string, pin: string) => req<Skill>('POST', `/api/skills/${enc(id)}/update`, { pin }),
  rollbackSkill: (id: string, version: number) => req<Skill>('POST', `/api/skills/${enc(id)}/rollback`, { version }),
  skillUsage: (days: number) => req<SkillUsageReport>('GET', `/api/skills/usage?days=${days}`),
}

/** Query keys; every repo-scoped key starts with `['repo', repo]` (see `./index.ts`). */
export const skillsKeys = {
  skills: ['skills'] as const,
  skill: (id: string) => ['skills', id] as const,
  skillRules: ['skill-rules'] as const,
  skillUpdates: ['skill-updates'] as const,
  skillUpdatePreview: (id: string) => ['skill-update-preview', id] as const,
  skillUsage: (days: number) => ['skill-usage', days] as const,
  skillsActive: (repo: string, chat: string) => ['skills-active', repo, chat] as const,
}
