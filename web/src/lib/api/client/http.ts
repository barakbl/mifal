// What every feature module of the API client uses: one typed fetch, and the address helpers.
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

export async function req<T>(method: string, url: string, body?: unknown): Promise<T> {
  const res = await fetch(url, {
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
