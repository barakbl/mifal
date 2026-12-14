import { useSyncExternalStore } from 'react'
import type { AttentionItem } from '@/lib/api/types'
import { NOTIFY_KINDS } from './kinds'

/** Browser notifications for attention items (docs/attention.md). All state is per browser, in localStorage, so tabs agree. */
const PREF_KEY = 'mifal-notify'
const NOTIFIED_KEY = 'mifal-notified'
const FOCUS_KEY = 'mifal-focus'
const KEEP_MS = 7 * 24 * 3600_000
const KEEP_MAX = 300
/** A focus record older than this is a tab that went away without clearing it (tabs refresh theirs every 10 s). */
export const FOCUS_FRESH_MS = 25_000

export type Permission = NotificationPermission | 'unsupported'

export function readPermission(): Permission {
  return typeof Notification === 'undefined' ? 'unsupported' : Notification.permission
}

function read<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key)
    return raw ? (JSON.parse(raw) as T) : fallback
  } catch {
    return fallback
  }
}
function write(key: string, value: unknown) {
  try { localStorage.setItem(key, JSON.stringify(value)) } catch { /* storage full or blocked: notifications may repeat, nothing breaks */ }
}

// --- the switch ---
const listeners = new Set<() => void>()
const emit = () => listeners.forEach((l) => l())
function subscribe(l: () => void) {
  listeners.add(l)
  window.addEventListener('storage', l)
  return () => { listeners.delete(l); window.removeEventListener('storage', l) }
}
function readPref(): boolean {
  try { return localStorage.getItem(PREF_KEY) === '1' } catch { return false }
}

export function setNotifyPref(on: boolean) {
  try {
    if (on) localStorage.setItem(PREF_KEY, '1')
    else localStorage.removeItem(PREF_KEY)
  } catch { /* storage blocked: the switch stays off */ }
  emit()
}
/** The switch of this browser (off by default). */
export function useNotifyPref(): boolean {
  return useSyncExternalStore(subscribe, readPref, () => false)
}

// --- one notification per item id, across tabs and reloads ---
type Notified = Record<string, number>

/** Drops stale and surplus entries, but never an id that is still listed (those are touched, so a long wait is not announced twice). */
function prune(m: Notified, now: number, listed: Set<string>): Notified {
  const kept = Object.entries(m).filter(([id, t]) => listed.has(id) || now - t < KEEP_MS)
  const keep = kept.filter(([id]) => listed.has(id))
  const room = Math.max(0, KEEP_MAX - keep.length)
  const rest = kept.filter(([id]) => !listed.has(id)).sort((a, b) => b[1] - a[1]).slice(0, room)
  return Object.fromEntries([...keep, ...rest])
}

function claimSync(ids: string[]): string[] {
  const now = Date.now()
  const raw = read<Notified>(NOTIFIED_KEY, {})
  const listed = new Set(ids)
  const m = prune(raw, now, listed)
  const won = ids.filter((id) => !(id in m))
  for (const id of listed) m[id] = now
  write(NOTIFIED_KEY, m)
  return won
}

/** Marks the ids as notified and returns the ones this tab was first to take (a Web Lock makes it atomic across tabs). */
export async function claimIds(ids: string[]): Promise<string[]> {
  if (!ids.length) return []
  const locks = typeof navigator === 'undefined' ? undefined : navigator.locks
  if (!locks) return claimSync(ids)
  return locks.request('mifal-notify', async () => claimSync(ids))
}

/** Records ids as already notified, so turning the switch on does not announce what was waiting before. */
export function markNotified(ids: string[]) {
  claimSync(ids)
}

// --- no notification for what the owner is looking at ---
type Focus = Record<string, { path: string; ts: number }>

export const TAB_ID = Math.random().toString(36).slice(2)

/** This tab shows `path` and is visible and focused; null clears the record. */
export function setFocusRecord(path: string | null, tab = TAB_ID) {
  const m = read<Focus>(FOCUS_KEY, {})
  const now = Date.now()
  for (const [k, v] of Object.entries(m)) if (now - v.ts > FOCUS_FRESH_MS * 4) delete m[k]
  if (path === null) delete m[tab]
  else m[tab] = { path, ts: now }
  write(FOCUS_KEY, m)
}

/** True when a visible, focused tab shows the item's page (or the inbox, which lists it). */
export function shouldSuppress(item: AttentionItem, now = Date.now()): boolean {
  const m = read<Focus>(FOCUS_KEY, {})
  return Object.values(m).some((f) => now - f.ts <= FOCUS_FRESH_MS && (f.path === item.link || f.path === '/inbox'))
}

export const isNotifyKind = (i: AttentionItem) => NOTIFY_KINDS.includes(i.kind)

export function notificationTitle(i: AttentionItem): string {
  return i.issue_number == null ? i.repo_name : `${i.repo_name} #${i.issue_number}`
}
