// SHARED CONTRACT — thin typed fetch client. Query keys: see `qk` below.
import type {
  AgentDetail, AgentSummary, Board, CheckDetail, CheckSummary, CreateFactoryRequest, DoctorReport,
  Factory, FactoryDetail, FactorySummary, IssueDetail, MoveIssueRequest, RetryRequest, RunDetail, RunEvent,
  RunSummary, RuntimeSettings, RuntimeStatus, StepDetail, TracePage,
} from './types'

export class HttpError extends Error {
  status: number
  /** parsed JSON body (e.g. ActivationError for a 422 on setActiveFactory) */
  body: unknown
  constructor(status: number, message: string, body?: unknown) {
    super(message)
    this.status = status
    this.body = body
  }
}

async function req<T>(method: string, url: string, body?: unknown): Promise<T> {
  const res = await fetch(url, {
    method,
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (!res.ok) {
    let msg = res.statusText
    let body: unknown
    try {
      body = await res.json()
      const j = body as { detail?: unknown }
      msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail)
    } catch { /* ignore */ }
    throw new HttpError(res.status, msg, body)
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T)
}

const enc = encodeURIComponent

export const api = {
  listFactories: () => req<FactorySummary[]>('GET', '/api/factories'),
  getFactory: (name: string) => req<FactoryDetail>('GET', `/api/factories/${enc(name)}`),
  createFactory: (body: CreateFactoryRequest) => req<FactoryDetail>('POST', '/api/factories', body),
  saveFactory: (name: string, factory: Factory) => req<FactoryDetail>('PUT', `/api/factories/${enc(name)}`, factory),
  deleteFactory: (name: string) => req<void>('DELETE', `/api/factories/${enc(name)}`),
  saveDraft: (name: string, factory: Factory) =>
    req<{ draft_updated_at: string }>('PUT', `/api/factories/${enc(name)}/draft`, factory),
  discardDraft: (name: string) => req<void>('DELETE', `/api/factories/${enc(name)}/draft`),
  listAgents: () => req<AgentSummary[]>('GET', '/api/agents'),
  getAgent: (file: string) => req<AgentDetail>('GET', `/api/agents/${enc(file)}`),
  listChecks: () => req<CheckSummary[]>('GET', '/api/checks'),
  getCheck: (id: number) => req<CheckDetail>('GET', `/api/checks/${id}`),

  // ---- phase 2: runtime (docs/phase2.md §10)
  getBoard: () => req<Board>('GET', '/api/board'),
  sync: () => req<RuntimeStatus>('POST', '/api/sync'),
  getIssue: (n: number) => req<IssueDetail>('GET', `/api/issues/${n}`),
  moveIssue: (n: number, body: MoveIssueRequest) => req<Board>('POST', `/api/issues/${n}/move`, body),
  cancelIssue: (n: number) => req<RunSummary>('POST', `/api/issues/${n}/cancel`),
  retryIssue: (n: number, body: RetryRequest) => req<RunSummary>('POST', `/api/issues/${n}/retry`, body),
  listRuns: (ticket?: string) =>
    req<RunSummary[]>('GET', ticket ? `/api/runs?ticket=${enc(ticket)}` : '/api/runs'),
  getRun: (ticket: string, seq: number) => req<RunDetail>('GET', `/api/runs/${enc(ticket)}/${seq}`),
  getRunEvents: (ticket: string, seq: number) => req<RunEvent[]>('GET', `/api/runs/${enc(ticket)}/${seq}/events`),
  getStep: (ticket: string, seq: number, step: string) =>
    req<StepDetail>('GET', `/api/runs/${enc(ticket)}/${seq}/steps/${enc(step)}`),
  getTrace: (ticket: string, seq: number, step: string, offset = 0, limit = 500) =>
    req<TracePage>('GET', `/api/runs/${enc(ticket)}/${seq}/steps/${enc(step)}/trace?offset=${offset}&limit=${limit}`),
  /** raw text: diff.patch, stdout.log, stderr.log, prompt.md, output.md, blobs/<n>.txt */
  getStepFile: async (ticket: string, seq: number, step: string, name: string): Promise<string> => {
    const res = await fetch(`/api/runs/${enc(ticket)}/${seq}/steps/${enc(step)}/files/${name.split('/').map(enc).join('/')}`)
    if (!res.ok) throw new HttpError(res.status, res.statusText)
    return res.text()
  },
  getRuntime: () => req<RuntimeStatus>('GET', '/api/runtime'),
  pauseRuntime: () => req<RuntimeStatus>('POST', '/api/runtime/pause'),
  resumeRuntime: () => req<RuntimeStatus>('POST', '/api/runtime/resume'),
  setActiveFactory: (name: string) => req<RuntimeStatus>('PUT', '/api/runtime/active-factory', { name }),
  getSettings: () => req<RuntimeSettings>('GET', '/api/settings'),
  saveSettings: (body: RuntimeSettings) => req<RuntimeSettings>('PUT', '/api/settings', body),
  getDoctor: () => req<DoctorReport>('GET', '/api/doctor'),
  explore: () => req<RunSummary>('POST', '/api/explore'),
}

/** SSE endpoint (see lib/api/events.ts) */
export const EVENTS_URL = '/api/events'

export const qk = {
  factories: ['factories'] as const,
  factory: (name: string) => ['factory', name] as const,
  agents: ['agents'] as const,
  agent: (file: string) => ['agent', file] as const,
  checks: ['checks'] as const,
  check: (id: number) => ['check', id] as const,
  // phase 2
  board: ['board'] as const,
  runtime: ['runtime'] as const,
  settings: ['settings'] as const,
  doctor: ['doctor'] as const,
  issue: (n: number) => ['issue', n] as const,
  runs: (ticket?: string) => ['runs', ticket ?? '*'] as const,
  run: (ticket: string, seq: number) => ['run', ticket, seq] as const,
  runEvents: (ticket: string, seq: number) => ['run', ticket, seq, 'events'] as const,
  step: (ticket: string, seq: number, step: string) => ['run', ticket, seq, 'step', step] as const,
  stepFile: (ticket: string, seq: number, step: string, name: string) =>
    ['run', ticket, seq, 'step', step, 'file', name] as const,
}
