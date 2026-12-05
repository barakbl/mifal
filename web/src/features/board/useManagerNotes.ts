import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useMemo } from 'react'
import { toast } from 'sonner'
import { api, qk } from '@/lib/api/client'
import { useNow } from '@/lib/format-run'
import { notesFor, type ManagerNoteData } from './noteFor'

/** The notes of the board's cards, from one pair of queries shared with the toolbar (nothing while the manager is off). */
export function useManagerNotes(repo: string): { notes: Map<number, ManagerNoteData>; undo: (eventId: number) => void; undoing: number | null } {
  const qc = useQueryClient()
  const status = useQuery({ queryKey: qk.managerStatus(repo), queryFn: () => api.getManagerStatus(repo), retry: false, staleTime: 15_000 })
  const enabled = status.data?.enabled === true
  const events = useQuery({
    queryKey: qk.managerEvents(repo), queryFn: () => api.listManagerEvents(repo), enabled, retry: false, refetchInterval: 30_000,
  })
  const problems = useQuery({
    queryKey: qk.managerProblems(repo), queryFn: () => api.listManagerProblems(repo), enabled, retry: false, refetchInterval: 30_000,
  })
  const now = useNow(enabled, 60_000)
  const undo = useMutation({
    mutationFn: (id: number) => api.undoManagerEvent(repo, id),
    onSuccess: (res) => toast.success(res.message || 'Undone'),
    onError: (e: Error) => toast.error('Could not undo', { description: e.message }),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: ['repo', repo, 'manager'] })
      void qc.invalidateQueries({ queryKey: ['repo', repo] })
      void qc.invalidateQueries({ queryKey: ['attention'] })
    },
  })
  const notes = useMemo(
    () => (enabled ? notesFor(problems.data ?? [], events.data ?? [], now) : new Map<number, ManagerNoteData>()),
    [enabled, problems.data, events.data, now],
  )
  return { notes, undo: undo.mutate, undoing: undo.isPending ? (undo.variables ?? null) : null }
}
