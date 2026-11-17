// SHARED CONTRACT — thin typed fetch client. Query keys: see `qk` below.
import type {
  AgentDetail, AgentSummary, CheckDetail, CheckSummary, CreateFactoryRequest,
  Factory, FactoryDetail, FactorySummary,
} from './types'

export class HttpError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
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
    try {
      const j = await res.json()
      msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail)
    } catch { /* ignore */ }
    throw new HttpError(res.status, msg)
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
}

export const qk = {
  factories: ['factories'] as const,
  factory: (name: string) => ['factory', name] as const,
  agents: ['agents'] as const,
  agent: (file: string) => ['agent', file] as const,
  checks: ['checks'] as const,
  check: (id: number) => ['check', id] as const,
}
