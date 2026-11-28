import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, qk } from '@/lib/api/client'
import { useRepoId } from '@/lib/repo'

export function useFollowUps() {
  const repo = useRepoId()
  return useQuery({ queryKey: qk.followUps(repo), queryFn: () => api.listFollowUps(repo) })
}

/** Close an item, or open a ticket from it; either way it leaves the pending list. */
export function useFollowUpActions() {
  const repo = useRepoId()
  const qc = useQueryClient()
  const done = () => qc.invalidateQueries({ queryKey: qk.followUps(repo) })
  const close = useMutation({
    mutationFn: (id: number) => api.closeFollowUp(repo, id),
    onSuccess: () => { toast.success('Closed'); void done() },
    onError: (e: Error) => { toast.error('Could not close it', { description: e.message }); void done() },
  })
  const ticket = useMutation({
    mutationFn: (id: number) => api.ticketFromFollowUp(repo, id),
    onSuccess: (c) => { toast.success(`Created ticket #${c.number}${c.workflow ? ` in ${c.workflow} ${c.started ? 'Ready' : 'Backlog'}` : ''}`, c.url ? { action: { label: 'Open', onClick: () => window.open(c.url, '_blank', 'noopener') } } : undefined); void done() },
    onError: (e: Error) => { toast.error('Could not create the ticket', { description: e.message }); void done() },
  })
  return { close, ticket }
}
