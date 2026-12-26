import type {
  Autonomy,
  BulkApplyResult,
  CloseRequest,
  RepoLabel,
  TriageFilters,
  TriageList,
  TriageRequest,
  TriageResult,
  UndoBatchResult,
} from '../types'
import { withAuthorConfirm } from './author'
import { r, req } from './http'

export const triageApi = {
  /** Untriaged tickets of every repo (or `repo`) plus the recently triaged ones (docs/triage.md). */
  getTriage: (f: TriageFilters = {}) => {
    const qs = new URLSearchParams()
    if (f.repo) qs.set('repo', f.repo)
    if (f.min_age_days != null) qs.set('min_age_days', String(f.min_age_days))
    if (f.max_age_days != null) qs.set('max_age_days', String(f.max_age_days))
    const s = qs.toString()
    return req<TriageList>('GET', `/api/triage${s ? `?${s}` : ''}`)
  },
  /** Apply the stored suggestion of each ticket as one batch. */
  applyTriage: (repo: string, numbers: number[], autonomy?: Autonomy, ready?: boolean) => {
    const send = (b: { numbers: number[]; autonomy?: Autonomy; ready?: boolean; ok_texts?: Record<string, string> }) =>
      req<BulkApplyResult>('POST', r(repo, '/triage/apply'), b)
    const body = { numbers, ...(autonomy ? { autonomy } : {}), ...(ready ? { ready } : {}) }
    return ready ? withAuthorConfirm(body, send) : send(body) // another author's tickets are asked about in one question
  },
  /** The repo's existing GitHub labels (name, colour) for the label picker; the server leaves out `mifal:` ones. */
  getRepoLabels: (repo: string) => req<{ labels: RepoLabel[] }>('GET', r(repo, '/triage/labels')),
  closeTriage: (repo: string, number: number, body: CloseRequest) => req<TriageResult>('POST', r(repo, `/triage/${number}/close`), body),
  undoTriage: (repo: string, number: number) => req<TriageResult>('POST', r(repo, `/triage/${number}/undo`)),
  undoTriageBatch: (repo: string, batch: string) => req<UndoBatchResult>('POST', r(repo, '/triage/undo-batch'), { batch }),
  // per repo: triage of new tickets (docs/triage.md). 409 = already triaged, 422 = refused, 502 = GitHub failed
  getRepoTriage: (repo: string) => req<TriageList>('GET', r(repo, '/triage')),
  triageTicket: (repo: string, number: number, body: TriageRequest) => {
    const send = (b: TriageRequest) => req<TriageResult>('POST', r(repo, `/triage/${number}`), b)
    return body.ready ? withAuthorConfirm(body, send) : send(body)
  },
}

/** Query keys; every repo-scoped key starts with `['repo', repo]` (see `./index.ts`). */
export const triageKeys = {
  /** `['triage']` is the prefix of every filter variant */
  triageList: (f: TriageFilters = {}) => ['triage', f] as const,
  repoLabels: (repo: string) => ['repo', repo, 'triage-labels'] as const,
  triage: (repo: string) => ['repo', repo, 'triage'] as const,
}
