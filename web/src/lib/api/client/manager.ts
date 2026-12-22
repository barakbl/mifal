import type {
  InspectorView,
  ManagerCatalogEntry,
  ManagerChatResponse,
  ManagerDaySummary,
  ManagerEvent,
  ManagerEventFilter,
  ManagerProblem,
  ManagerStatus,
  RunChatRequest,
} from '../types'
import { r, req } from './http'

export const managerApi = {
  /** the board manager (docs/manager.md): run the suggestion `option` of a problem, or dismiss it */
  applyManagerOption: (repo: string, key: string, option: number) =>
    req<{ ok: boolean; message: string }>('POST', r(repo, `/manager/problems/${key}/apply`), { option }),
  /** Discuss (#416): the run chat with the item's analysis, options and events; `act` applies an action it proposed;
   * `promote` makes the offered action automatic for this repo */
  managerChat: (repo: string, key: string, body: RunChatRequest) =>
    req<ManagerChatResponse>('POST', r(repo, `/manager/problems/${key}/chat`), body),
  managerAct: (repo: string, key: string, a: { action: string; params: Record<string, unknown>; label: string }) =>
    req<{ ok: boolean; message: string }>('POST', r(repo, `/manager/problems/${key}/act`), a),
  promoteManagerAction: (repo: string, key: string) =>
    req<{ ok: boolean; message: string }>('POST', r(repo, `/manager/problems/${key}/promote`)),
  dismissManagerProblem: (repo: string, key: string) =>
    req<{ ok: boolean; message: string }>('POST', r(repo, `/manager/problems/${key}/dismiss`)),
  /** The owner's decision on an orphaned stub (#651): a follow-up ticket, wait on another ticket, or drop it */
  resolveStub: (repo: string, id: number, body: { action: 'ticket' | 'repoint' | 'drop'; ticket?: number; note?: string }) =>
    req<{ ok: boolean; message: string }>('POST', r(repo, `/stubs/${id}/resolve`), body),
  /** Pause and Undo (#412): is the manager on and paused, its log, take back one of its actions */
  getManagerCatalog: () => req<ManagerCatalogEntry[]>('GET', '/api/manager/catalog'),
  getManagerStatus: (repo: string) => req<ManagerStatus>('GET', r(repo, '/manager/status')),
  setManagerPaused: (repo: string, paused: boolean) => req<ManagerStatus>('PUT', r(repo, '/manager/pause'), { paused }),
  listManagerEvents: (repo: string, limit = 50) => req<ManagerEvent[]>('GET', r(repo, `/manager/events?limit=${limit}`)),
  listManagerProblems: (repo: string) => req<ManagerProblem[]>('GET', r(repo, '/manager/problems')),
  /** the activity log page (#414): filtered and paged events, and the per-day summary */
  queryManagerEvents: (repo: string, f: ManagerEventFilter = {}) => {
    const q = new URLSearchParams()
    for (const [k, v] of Object.entries(f)) if (v !== undefined && v !== false) q.set(k, String(v))
    return req<ManagerEvent[]>('GET', r(repo, `/manager/events?${q}`))
  },
  getManagerSummary: (repo: string, days = 14) => req<ManagerDaySummary[]>('GET', r(repo, `/manager/summary?days=${days}`)),
  getInspector: (repo: string, number: number) => req<InspectorView>('GET', r(repo, `/umbrella/${number}/inspector`)),
  sendInspectorNote: (repo: string, number: number, id: string) =>
    req<{ ok: boolean; message: string }>('POST', r(repo, `/umbrella/${number}/inspector/notes/${id}/send`)),
  retryIntegration: (repo: string, number: number) =>
    req<{ ok: boolean; message: string }>('POST', r(repo, `/umbrella/${number}/integration/retry`)),
  undoManagerEvent: (repo: string, id: number) => req<{ ok: boolean; message: string }>('POST', r(repo, `/manager/events/${id}/undo`)),
}

/** Query keys; every repo-scoped key starts with `['repo', repo]` (see `./index.ts`). */
export const managerKeys = {
  managerCatalog: ['manager', 'catalog'] as const,
  managerStatus: (repo: string) => ['repo', repo, 'manager', 'status'] as const,
  managerEvents: (repo: string) => ['repo', repo, 'manager', 'events'] as const,
  managerProblems: (repo: string) => ['repo', repo, 'manager', 'problems'] as const,
  managerLog: (repo: string, f: object) => ['repo', repo, 'manager', 'log', f] as const,
  managerSummary: (repo: string, days = 14) => ['repo', repo, 'manager', 'summary', days] as const,
  inspector: (repo: string, ticket: string, seq: number) => ['repo', repo, 'run', ticket, seq, 'inspector'] as const,
}
