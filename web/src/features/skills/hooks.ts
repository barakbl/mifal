import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, qk } from '@/lib/api/client'
import type { ApproveSkillRequest, SkillRule, SkillSource, UpdateSkillRequest } from '@/lib/api/types'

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
