import type {
  CreateFollowUpTicketRequest,
  CreatedIssue,
  FixedFollowUp,
  FollowUp,
  FollowUpFilters,
  FollowUpsChatRequest,
  FollowUpsChatResponse,
  FollowUpsTicketRequest,
  LinkFollowUpsRequest,
  TriageSummary,
} from '../types'
import { r, req } from './http'

export const followUpsApi = {
  listFollowUps: (repo: string, filters: FollowUpFilters = {}, links = false) => {
    const q = new URLSearchParams()
    if (links) q.set('links', '1')
    for (const [k, v] of Object.entries(filters)) if (v) q.set(k, v)
    return req<FollowUp[]>('GET', r(repo, `/follow-ups${q.size ? `?${q}` : ''}`))
  },
  listTriagedFollowUps: (repo: string) => req<FollowUp[]>('GET', r(repo, '/follow-ups?status=triaged')),
  followUpTriageSummary: (repo: string) => req<TriageSummary>('GET', r(repo, '/follow-ups/triage-summary')),
  reopenFollowUp: (repo: string, id: number) => req<FollowUp>('POST', r(repo, `/follow-ups/${id}/reopen`)),
  closeFollowUp: (repo: string, id: number) => req<FollowUp>('POST', r(repo, `/follow-ups/${id}/close`)),
  ticketFromFollowUp: (repo: string, id: number, body?: CreateFollowUpTicketRequest) =>
    req<CreatedIssue>('POST', r(repo, `/follow-ups/${id}/ticket`), body),
  closeFollowUps: (repo: string, ids: number[]) => req<FollowUp[]>('POST', r(repo, '/follow-ups/close'), { ids }),
  ticketFromFollowUps: (repo: string, body: FollowUpsTicketRequest) => req<CreatedIssue>('POST', r(repo, '/follow-ups/ticket'), body),
  checkFixedFollowUps: (repo: string, ids: number[]) => req<FixedFollowUp[]>('POST', r(repo, '/follow-ups/check-fixed'), { ids }),
  followUpsChat: (repo: string, body: FollowUpsChatRequest) => req<FollowUpsChatResponse>('POST', r(repo, '/follow-ups/chat'), body),
  linkFollowUps: (repo: string, body: LinkFollowUpsRequest) => req<FollowUp[]>('POST', r(repo, '/follow-ups/link'), body),
}

/** Query keys; every repo-scoped key starts with `['repo', repo]` (see `./index.ts`). */
export const followUpsKeys = {
  followUps: (repo: string) => ['repo', repo, 'follow-ups'] as const,
  followUpTriage: (repo: string) => ['repo', repo, 'follow-ups', 'triage'] as const,
}
