import { useMemo } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, qk } from '@/lib/api/client'
import type { CreateIssueRequest, FollowUpsChatRequest, FollowUpsTicketRequest, LinkFollowUpsRequest } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'

/** `links`: also ask the server for the file links, which cost a host lookup (the grouped page shows them). */
export function useFollowUps(links = false) {
  const repo = useRepoId()
  return useQuery({ queryKey: [...qk.followUps(repo), { links }], queryFn: () => (links ? api.listFollowUps(repo, {}, true) : api.listFollowUps(repo)) })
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

/** The `mifal-156-followups-grouped` toggle: `null` while loading, false when off or the setting cannot be read. */
export function useGroupedFollowUps(): boolean | null {
  const q = useQuery({ queryKey: qk.globalSettings, queryFn: () => api.getGlobalSettings(), staleTime: 30_000, retry: false })
  if (q.isPending) return null
  return q.data?.followups_grouped === true
}

/** The `mifal-157-followups-chat` toggle: false while loading, when off, or when the setting cannot be read. */
export function useFollowUpsChatEnabled(): boolean {
  const q = useQuery({ queryKey: qk.globalSettings, queryFn: () => api.getGlobalSettings(), staleTime: 30_000, retry: false })
  return q.data?.followups_chat === true
}

export function useFollowUpsChat() {
  const repo = useRepoId()
  return useMutation({ mutationFn: (body: FollowUpsChatRequest) => api.followUpsChat(repo, body) })
}

/** Per-id actions of the grouped page. They share no state, so two can run at once. */
export function useFollowUpOps() {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMemo(() => ({
    refresh: () => qc.invalidateQueries({ queryKey: qk.followUps(repo) }),
    close: (id: number) => api.closeFollowUp(repo, id),
    closeMany: (ids: number[]) => api.closeFollowUps(repo, ids),
    createIssue: (body: CreateIssueRequest) => api.createIssue(repo, body),
    link: (body: LinkFollowUpsRequest) => api.linkFollowUps(repo, body),
    ticket: (id: number, workflow: string) => api.ticketFromFollowUp(repo, id, { workflow }),
    ticketFromMany: (body: FollowUpsTicketRequest) => api.ticketFromFollowUps(repo, body),
    checkFixed: (ids: number[]) => api.checkFixedFollowUps(repo, ids),
  }), [repo, qc])
}
