import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, qk } from '@/lib/api/client'
import type { SkillSource, UpdateSkillRequest } from '@/lib/api/types'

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
