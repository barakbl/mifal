import type { QueryClient } from '@tanstack/react-query'
import { useSyncExternalStore } from 'react'
import { toast } from 'sonner'
import { api } from '@/lib/api/client'
import type { ChallengeLookRequest, ChallengeLookResult } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { cardRef } from './lib'

/**
 * The looks that run (or ended) in this window. It lives outside every component: a look takes minutes, and the dialog that
 * started it may be closed, remounted by a resize, or left for another page before the answer comes. The answer is shown
 * from here, by a toast, so it is never lost. One look per key (repo + run + subject) at a time.
 */
export interface LookEntry {
  id: number
  status: 'pending' | 'done' | 'error'
  result?: ChallengeLookResult
  error?: string
  /** how many forms show this look now: a form shows the answer itself, a toast is for when none does */
  watchers: number
  informed: boolean
}

let seq = 0
let entries: Record<string, LookEntry> = {}
const listeners = new Set<() => void>()
const emit = () => { entries = { ...entries }; listeners.forEach((l) => l()) }
const subscribe = (l: () => void) => { listeners.add(l); return () => { listeners.delete(l) } }

export const lookKey = (repo: string, run: string, subject: string): string => `${repo}|${run}|${subject}`
export const lookEntry = (key: string): LookEntry | undefined => entries[key]
export const lookIsPending = (key: string): boolean => entries[key]?.status === 'pending'

export function useLookEntry(key: string): LookEntry | undefined {
  return useSyncExternalStore(subscribe, () => entries[key])
}

/** A form counts itself as a watcher while it is mounted. */
export function watchLook(key: string, delta: 1 | -1): void {
  const e = entries[key]
  if (e) e.watchers = Math.max(0, e.watchers + delta)
  else pendingWatchers[key] = Math.max(0, (pendingWatchers[key] ?? 0) + delta)
}
const pendingWatchers: Record<string, number> = {}

/** Tell the owner, once, that closing the dialog does not stop the look. */
export function noteLookGoesOn(key: string): void {
  const e = entries[key]
  if (!e || e.status !== 'pending' || e.informed) return
  e.informed = true
  toast.info('The look goes on. You will see the result here when it ends.')
}

/** The card a look just made while the board was open (#1312 D24): the board says so and outlines it; elsewhere a toast opens it. */
let made: { repo: string; id: number } | null = null
const madeListeners = new Set<() => void>()
const emitMade = () => { made = made ? { ...made } : null; madeListeners.forEach((l) => l()) }
export function useMadeCard(): { repo: string; id: number } | null {
  return useSyncExternalStore((l) => { madeListeners.add(l); return () => { madeListeners.delete(l) } }, () => made)
}
export function clearMadeCard(): void { made = null; emitMade() }
const onBoard = (repo: string): boolean => window.location.pathname.replace(/\/$/, '') === repoPath(repo, '/challenger')

const openCard = (repo: string, id: number) => { window.location.assign(repoPath(repo, `/challenger/${id}`)) }

function announce(repo: string, e: LookEntry): void {
  const r = e.result
  if (r && (r.outcome === 'card' || r.outcome === 'joined') && r.challenge_id != null) {
    const id = r.challenge_id
    if (r.outcome === 'card' && onBoard(repo)) { made = { repo, id }; emitMade(); return }
    toast.success(r.outcome === 'joined' ? `Joined the open card ${cardRef(id)}` : `Card ${cardRef(id)} made`, {
      duration: Infinity, closeButton: true, // it stays until you open or close it: the card is the answer you asked for
      action: { label: 'Open', onClick: () => openCard(repo, id) },
    })
    return
  }
  if (e.watchers > 0) return // the form is open and shows the failure itself
  toast.error(e.status === 'error' ? (e.error ?? 'The look was refused.') : (r?.reason || 'The look made no card.'), { duration: Infinity, closeButton: true })
}

/** Start one look. Does nothing while the same look is running. Never starts a second one by itself. */
export function startLook(qc: QueryClient, repo: string, key: string, body: ChallengeLookRequest): void {
  if (lookIsPending(key)) return
  const entry: LookEntry = { id: ++seq, status: 'pending', watchers: entries[key]?.watchers ?? pendingWatchers[key] ?? 0, informed: false }
  delete pendingWatchers[key]
  entries[key] = entry
  emit()
  const settle = (patch: Partial<LookEntry>) => {
    const cur = entries[key]
    if (!cur || cur.id !== entry.id) return
    const next = { ...cur, ...patch }
    entries[key] = next // a new object: a subscriber re-renders on it
    announce(repo, next)
    emit()
    void qc.invalidateQueries({ queryKey: ['repo', repo, 'challenges'] })
  }
  api.challengeLook(repo, body).then(
    (result) => settle({ status: 'done', result }),
    (err: unknown) => settle({ status: 'error', error: err instanceof Error ? err.message : String(err) }),
  )
}

/**
 * A look at a card (the drawer's "Look closer") that failed, by card id: the card on the board says so with Retry, the drawer
 * with "Try the look again" (#1312 D24). A look that works clears it.
 */
let failedCards: Record<number, string> = {}
const failedListeners = new Set<() => void>()
export function setCardLookError(id: number, message: string | null): void {
  const next = { ...failedCards }
  if (message === null) delete next[id]
  else next[id] = message
  failedCards = next
  failedListeners.forEach((l) => l())
}
export function useCardLookErrors(): Record<number, string> {
  return useSyncExternalStore((l) => { failedListeners.add(l); return () => { failedListeners.delete(l) } }, () => failedCards)
}

/** For tests: forget every look. */
export function resetLooks(): void { failedCards = {}; made = null; entries = {}; listeners.clear(); for (const k of Object.keys(pendingWatchers)) delete pendingWatchers[k] }
