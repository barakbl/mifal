// What every feature module of the API client uses: one typed fetch, and the address helpers.
import { askToConnect, needsOwner } from '@/lib/owner-connect'

export class HttpError extends Error {
  status: number
  /** parsed JSON body (e.g. ActivationError for a 422 on setActiveVersion) */
  body: unknown
  constructor(status: number, message: string, body?: unknown) {
    super(message)
    this.status = status
    this.body = body
  }
}

const SAFE = new Set(['GET', 'HEAD', 'OPTIONS'])

/** `fetch` for a call that may pass a gate. When the server answers 401 "only the owner can do this", the shared connect
 * dialog opens, and the same request is sent once more after the person connected. If they close it, the 401 is returned
 * as it is (so the caller rolls back). Reading never needs a key. */
export async function ownerFetch(url: string, init: RequestInit = {}): Promise<Response> {
  const res = await fetch(url, init)
  if (SAFE.has((init.method ?? 'GET').toUpperCase()) || !(await needsOwner(res))) return res
  try {
    await askToConnect()
  } catch {
    return res
  }
  return fetch(url, init)
}

export async function req<T>(method: string, url: string, body?: unknown): Promise<T> {
  const res = await ownerFetch(url, {
    method,
    // `X-Mifal-Client: page` says the owner reads: only the page may see the owner's own first picks (#1473)
    headers: body === undefined ? { 'X-Mifal-Client': 'page' } : { 'Content-Type': 'application/json', 'X-Mifal-Client': 'page' },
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

export const enc = encodeURIComponent

/** `?a=1&b=x&b=y` from the defined values of `p`; an array repeats its key. */
export const query = (p: object): string => {
  const qs = new URLSearchParams()
  for (const [k, v] of Object.entries(p)) {
    if (v === undefined || v === '') continue
    for (const x of Array.isArray(v) ? v : [v]) qs.append(k, String(x))
  }
  const s = qs.toString()
  return s ? `?${s}` : ''
}
/** `/api/repos/<repo>` + path: every phase-1/2 endpoint lives under its repo (docs/multirepo.md §6). */
export const r = (repo: string, path: string) => `/api/repos/${enc(repo)}${path}`

/** SSE endpoint for every repo (see lib/api/events.ts) */
export const EVENTS_URL = '/api/events'
