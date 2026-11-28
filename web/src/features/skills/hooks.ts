import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, HttpError, qk } from '@/lib/api/client'
import type { ApproveSkillRequest, SkillChatType, SkillRule, SkillSource, SkillUpdateStatus, UpdateSkillRequest } from '@/lib/api/types'

export function useSkills() {
  return useQuery({ queryKey: qk.skills, queryFn: () => api.listSkills() })
}

export function useSkill(id: string | null) {
  return useQuery({ queryKey: qk.skill(id ?? ''), queryFn: () => api.getSkill(id!), enabled: id != null })
}

/** What a source contains (every folder with a SKILL.md). */
export function usePreviewSkillImport() {
  return useMutation({ mutationFn: (source: SkillSource) => api.previewSkillImport(source) })
}

/** Type-ahead search of skills-hub.ai; only runs for a query of at least two characters. */
export const HUB_MIN_QUERY = 2
export function useHubSearch(q: string) {
  return useQuery({
    queryKey: ['skills', 'hub-search', q], queryFn: () => api.searchHubSkills(q), enabled: q.length >= HUB_MIN_QUERY,
    staleTime: 30_000, retry: false, placeholderData: keepPreviousData,
  })
}

/** Import the picked skills; the call returns once every summary is written. */
export function useImportSkills() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (v: { source: SkillSource; picks: string[] }) => api.importSkills(v),
    onSettled: () => { void qc.invalidateQueries({ queryKey: qk.skills }) },
  })
}

export function useUpdateSkill(id: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: UpdateSkillRequest) => api.updateSkill(id, body),
    onSuccess: () => { toast.success('Saved'); void qc.invalidateQueries({ queryKey: qk.skills }) },
    onError: (e: Error) => toast.error('Could not save the skill', { description: e.message }),
  })
}

export function useDeleteSkill() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => api.deleteSkill(id),
    onSuccess: () => { toast.success('Skill deleted'); void qc.invalidateQueries({ queryKey: qk.skills }) },
    onError: (e: Error) => toast.error('Could not delete the skill', { description: e.message }),
  })
}

export function useSkillRules() {
  return useQuery({ queryKey: qk.skillRules, queryFn: () => api.listSkillRules() })
}

export function usePutSkillRules() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (v: { id: string; rules: SkillRule[] }) => api.putSkillRules(v.id, v.rules),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: qk.skillRules })
      void qc.invalidateQueries({ queryKey: qk.skills })
    },
    onError: (e: Error) => toast.error('Could not save where the skill is active', { description: e.message }),
  })
}

/** The enable review: save the tools the person allows, for the skill's current version. */
export function useApproveSkill() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (v: { id: string; body: ApproveSkillRequest }) => api.approveSkill(v.id, v.body),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: qk.skills }) },
    onError: (e: Error) => toast.error('Could not approve the skill', { description: e.message }),
  })
}

/** Change priorities (higher first): only the skills whose number changed are patched. */
export function useReorderSkills() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (changes: { id: string; priority: number }[]) =>
      Promise.all(changes.map((c) => api.updateSkill(c.id, { priority: c.priority }))),
    onSettled: () => { void qc.invalidateQueries({ queryKey: qk.skills }) },
    onError: (e: Error) => toast.error('Could not change the priority', { description: e.message }),
  })
}

/** The skills that are on for a repo and chat type, in priority order (the chats' buttons). */
export function useActiveSkills(repo: string, chat: SkillChatType) {
  return useQuery({ queryKey: qk.skillsActive(repo, chat), queryFn: () => api.activeSkills(repo, chat), enabled: Boolean(repo), staleTime: 30_000 })
}

/** The built-in Grill me: in the ticket and workflow chats its button starts the structured GrillFlow. */
export const GRILL_SKILL_ID = 'grill-me'

/** The skill a chat has loaded (client state: the chats are stateless). `resume` flips after its first answer. */
export interface LoadedSkill { id: string; label: string; icon: string; args: string; resume: boolean }

export const loadSkill = (s: { id: string; label: string; icon: string }, args: string): LoadedSkill => ({ id: s.id, label: s.label, icon: s.icon, args, resume: false })

/** The `skill` field of a chat request: the notes go with the first turn only. */
export const skillRef = (s: LoadedSkill | null) => (s ? { id: s.id, ...(s.resume ? { resume: true } : s.args ? { args: s.args } : {}) } : undefined)

/** True when the server refused the skill (turned off, no longer active, or its version changed). */
export const isSkillRefused = (e: unknown): boolean =>
  e instanceof HttpError && e.status === 409 && (e.body as { reason?: string } | undefined)?.reason === 'skill_refused'

export const refusedNote = (label: string) => `The ${label} skill is no longer available and was ended.`

/** The message a button press sends to start a skill. */
export const startMessage = (label: string, args: string) => `Start the ${label} skill.${args ? `\n\nNotes: ${args}` : ''}`

// ---- updates, versions, usage (toggle mifal-141-skill-updates)

/** The `skill_updates` global setting: everything below is hidden while it is off. */
export function useSkillUpdatesOn(): boolean {
  const q = useQuery({ queryKey: qk.globalSettings, queryFn: () => api.getGlobalSettings(), staleTime: 30_000 })
  return q.data?.skill_updates === true
}

/** The last update check per skill id (client state: nothing is stored on the server, nothing checks by itself). */
export function useSkillUpdateStatus(): Record<string, SkillUpdateStatus> {
  return useQuery<Record<string, SkillUpdateStatus>>({
    queryKey: qk.skillUpdates, queryFn: () => Promise.resolve({}), initialData: {}, staleTime: Infinity, gcTime: Infinity,
  }).data
}

/** The "Check for updates" button: all skills, or the given ids. */
export function useCheckSkillUpdates() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (ids?: string[]) => api.checkSkillUpdates(ids),
    onSuccess: (results) => {
      qc.setQueryData<Record<string, SkillUpdateStatus>>(qk.skillUpdates, (cur) => ({ ...cur, ...Object.fromEntries(results.map((r) => [r.skill_id, r])) }))
      const n = results.filter((r) => r.status === 'available').length
      toast.success(n > 0 ? `${n} update${n === 1 ? '' : 's'} available` : 'Everything is up to date')
    },
    onError: (e: Error) => toast.error('Could not check for updates', { description: e.message }),
  })
}

/** The diff and fresh summary of one skill's update; fetched when the review opens, never cached. */
export function useSkillUpdatePreview(id: string | null) {
  return useQuery({ queryKey: qk.skillUpdatePreview(id ?? ''), queryFn: () => api.previewSkillUpdate(id!), enabled: id != null, staleTime: 0, gcTime: 0, retry: false })
}

export function useApplySkillUpdate(id: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (pin: string) => api.applySkillUpdate(id, pin),
    onSuccess: () => {
      toast.success('Updated. Approve the new version to use it in chats.')
      qc.setQueryData<Record<string, SkillUpdateStatus>>(qk.skillUpdates, (cur) => {
        const { [id]: _gone, ...rest } = cur ?? {}
        return rest
      })
    },
    onSettled: () => { void qc.invalidateQueries({ queryKey: qk.skills }) },
    onError: (e: Error) => toast.error('Could not update the skill', { description: e.message }),
  })
}

export function useRollbackSkill(id: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (version: number) => api.rollbackSkill(id, version),
    onSuccess: (_s, version) => { toast.success(`Rolled back to version ${version}`) },
    onSettled: () => { void qc.invalidateQueries({ queryKey: qk.skills }) },
    onError: (e: Error) => toast.error('Could not roll back', { description: e.message }),
  })
}

export function useSkillUsage(days: number, enabled: boolean) {
  return useQuery({ queryKey: qk.skillUsage(days), queryFn: () => api.skillUsage(days), enabled })
}
