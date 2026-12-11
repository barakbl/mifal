import type { DailyEntry, DailyState, DailyStreamFrame, DailyView } from '@/lib/api/types'

export interface DailyLive {
  entries: DailyEntry[]
  state: DailyState
}

export type DailyAction =
  | { type: 'load'; view: DailyView }
  | { type: 'frame'; frame: DailyStreamFrame }

export const EMPTY_STATE: DailyState = { status: 'starting', speaking: null, waiting_for: [], present: 0 }

/** Merges entries by id: no duplicates, always ordered by id (so a replay after a reconnect changes nothing). */
export function mergeEntries(have: DailyEntry[], incoming: DailyEntry[]): DailyEntry[] {
  if (!incoming.length) return have
  const byId = new Map<number, DailyEntry>()
  for (const e of have) byId.set(e.id, e)
  let changed = false
  for (const e of incoming) {
    if (!byId.has(e.id)) changed = true
    byId.set(e.id, e)
  }
  if (!changed && incoming.every((e) => byId.get(e.id) === e)) return have
  return [...byId.values()].sort((a, b) => a.id - b.id)
}

export function dailyReducer(live: DailyLive, action: DailyAction): DailyLive {
  if (action.type === 'load') return { entries: mergeEntries(live.entries, action.view.entries), state: action.view.state }
  const f = action.frame
  if (f.type === 'entry') return { ...live, entries: mergeEntries(live.entries, [f.entry]) }
  return {
    ...live,
    state: { status: f.status, speaking: f.speaking ?? null, waiting_for: f.waiting_for ?? [], present: f.present ?? live.state.present },
  }
}

/** The cursor to resume after: the highest entry id seen (0 = from the start). */
export const cursorOf = (entries: DailyEntry[]) => (entries.length ? entries[entries.length - 1].id : 0)
