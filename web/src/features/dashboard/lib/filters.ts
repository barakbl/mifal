// Dashboard view state <-> URL search params. Everything the page shows is derived from these params, so reload,
// back and shared links restore the view.
import type { DashboardParams } from '@/lib/api/types'

export type WindowKey = '6h' | '24h' | '7d' | '30d' | 'custom'
export const WINDOWS: { key: Exclude<WindowKey, 'custom'>; label: string; ms: number }[] = [
  { key: '6h', label: '6h', ms: 6 * 3_600_000 },
  { key: '24h', label: '24h', ms: 24 * 3_600_000 },
  { key: '7d', label: '7d', ms: 7 * 86_400_000 },
  { key: '30d', label: '30d', ms: 30 * 86_400_000 },
]
export const DEFAULT_WINDOW: WindowKey = '7d'
export const STATUS_OPTIONS = ['running', 'queued', 'waiting', 'succeeded', 'failed', 'cancelled', 'interrupted'] as const
export const KIND_OPTIONS = ['issue', 'feedback', 'review', 'explore'] as const

export interface DashFilters {
  win: WindowKey
  /** custom range, ISO strings (only with win = custom) */
  from: string | null
  to: string | null
  repos: string[]
  boards: string[]
  status: string
  kind: string
  q: string
  /** failure reason (`error_reason`), implies failed runs */
  reason: string
  /** selected bar: `<repo>:<ticket>:<seq>` */
  run: string | null
}

export const emptyFilters = (): DashFilters => ({ win: DEFAULT_WINDOW, from: null, to: null, repos: [], boards: [], status: '', kind: '', q: '', reason: '', run: null })

const isFixedWin = (v: string | null): v is Exclude<WindowKey, 'custom'> => WINDOWS.some((w) => w.key === v)
const validIso = (v: string | null) => (v && !Number.isNaN(Date.parse(v)) ? v : null)

export function parseFilters(p: URLSearchParams): DashFilters {
  const win = p.get('win')
  const from = validIso(p.get('from'))
  const to = validIso(p.get('to'))
  // a custom window needs both ends in order; otherwise fall back to the default
  const custom = win === 'custom' && from != null && to != null && Date.parse(from) < Date.parse(to)
  return {
    win: custom ? 'custom' : isFixedWin(win) ? win : DEFAULT_WINDOW,
    from: custom ? from : null,
    to: custom ? to : null,
    repos: p.getAll('repo').filter(Boolean),
    boards: p.getAll('board').filter(Boolean),
    status: p.get('status') ?? '',
    kind: p.get('kind') ?? '',
    q: p.get('q') ?? '',
    reason: p.get('reason') ?? '',
    run: p.get('run') || null,
  }
}

/** Only non-default values are written, so a clean dashboard has a clean URL. */
export function toSearchParams(f: DashFilters): URLSearchParams {
  const p = new URLSearchParams()
  if (f.win !== DEFAULT_WINDOW) p.set('win', f.win)
  if (f.win === 'custom' && f.from && f.to) {
    p.set('from', f.from)
    p.set('to', f.to)
  }
  for (const r of f.repos) p.append('repo', r)
  for (const b of f.boards) p.append('board', b)
  if (f.status) p.set('status', f.status)
  if (f.kind) p.set('kind', f.kind)
  if (f.q) p.set('q', f.q)
  if (f.reason) p.set('reason', f.reason)
  if (f.run) p.set('run', f.run)
  return p
}

export function windowMs(f: DashFilters, now: number): { from: number; to: number } {
  if (f.win === 'custom' && f.from && f.to) return { from: Date.parse(f.from), to: Date.parse(f.to) }
  const w = WINDOWS.find((x) => x.key === f.win) ?? WINDOWS[2]
  return { from: now - w.ms, to: now }
}

export const ceilMinute = (t: number) => Math.ceil(t / 60_000) * 60_000

export function browserTz(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
  } catch {
    return 'UTC'
  }
}

/** The request. `now` is rounded UP to the minute: the key stays stable between ticks and a run created a second ago is inside. */
export function toApiParams(f: DashFilters, now: number, tz = browserTz()): DashboardParams {
  const minute = ceilMinute(now)
  const w = windowMs(f, minute)
  return {
    from: new Date(w.from).toISOString(),
    to: new Date(w.to).toISOString(),
    repo: f.repos.length ? f.repos : undefined,
    workflow: f.boards.length ? f.boards : undefined,
    status: f.status || undefined,
    kind: f.kind || undefined,
    q: f.q.trim() || undefined,
    reason: f.reason || undefined,
    tz,
  }
}

/** A board choice; a workflow id can exist in several repos, so it is one choice listing its repos. */
export interface BoardOption { id: string; name: string; repos: string[] }

/** Boards the filter offers: only those in the chosen repos (all boards when no repo is chosen). */
export function boardOptions(opts: BoardOption[], repos: string[]): BoardOption[] {
  return repos.length ? opts.filter((b) => b.repos.some((r) => repos.includes(r))) : opts
}

/** Choosing repos drops boards that no longer belong to any chosen repo. */
export function narrowBoards(boards: string[], opts: BoardOption[], repos: string[]): string[] {
  const ok = new Set(boardOptions(opts, repos).map((b) => b.id))
  return boards.filter((b) => ok.has(b))
}

export const selectionKey = (repo: string, ticket: string, seq: number) => `${repo}:${ticket}:${seq}`
export function parseSelection(run: string | null): { repo: string; ticket: string; seq: number } | null {
  if (!run) return null
  const m = /^(.+):([^:]+):(\d+)$/.exec(run)
  return m ? { repo: m[1], ticket: m[2], seq: Number(m[3]) } : null
}

/** Count of non-default filters, for the mobile "Filters" badge. */
export function activeFilterCount(f: DashFilters): number {
  return (f.win !== DEFAULT_WINDOW ? 1 : 0) + f.repos.length + f.boards.length + (f.status ? 1 : 0) + (f.kind ? 1 : 0) + (f.q ? 1 : 0) + (f.reason ? 1 : 0)
}
