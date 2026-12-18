import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'
import { api, HttpError, qk } from '@/lib/api/client'
import { REPO_ID_RE } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'

export function validateRepoId(id: string): string | null {
  if (!id) return 'Enter an id.'
  if (id.length > 40) return 'At most 40 characters.'
  if (!REPO_ID_RE.test(id)) return 'Lowercase letters, numbers and dashes; start with a letter or number.'
  return null
}

export interface AddRepoInput { path: string; id: string; name: string; explore: boolean }

/** Registers a folder as a repo (the phone form and the desktop panel share it): toast, close, open its board. */
export function useAddRepo(onClose: () => void) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [error, setError] = useState<string | null>(null)
  const m = useMutation({
    mutationFn: (v: AddRepoInput) => api.addRepo({ path: v.path, id: v.id, name: v.name.trim() || null, explore: v.explore }),
    onSuccess: async (res) => {
      await qc.invalidateQueries({ queryKey: qk.repos })
      toast.success(`Added ${res.repo.name}`, {
        description: [res.explore_run ? 'The explorer is running.' : null, ...res.notes].filter(Boolean).join(' ') || undefined,
      })
      onClose()
      navigate(repoPath(res.repo.id))
    },
    onError: (e: Error) => setError(e instanceof HttpError && e.status >= 500 ? `Server error: ${e.message}` : e.message),
  })
  return {
    add: (v: AddRepoInput) => { setError(null); m.mutate(v) },
    pending: m.isPending,
    error,
    clearError: () => setError(null),
  }
}
