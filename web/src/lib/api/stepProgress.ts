// #303: live counts of a running test step. `progress` events from the event stream land here and nowhere else: no
// query is invalidated, so an idle page makes no extra requests. The first value comes from the run detail
// (`step_progress`) or the board card (`progress`), read from the server's memory.
import { create } from 'zustand'
import { useOptionalRepoId } from '@/lib/repo'
import type { StepProgressData } from './types'

interface Store {
  byKey: Record<string, StepProgressData>
  put: (keys: string[], p: StepProgressData) => void
}

export const useStepProgressStore = create<Store>((set) => ({
  byKey: {},
  put: (keys, p) => set((s) => ({ byKey: { ...s.byKey, ...Object.fromEntries(keys.map((k) => [k, p])) } })),
}))

export const stepKey = (repo: string, ticket: string, seq: number, step: string) => `${repo}/${ticket}/${seq}/${step}`
/** the latest progress of any step of a run: what a board card shows */
export const runKey = (repo: string, ticket: string, seq: number) => `${repo}/${ticket}/${seq}`

/** an event's progress goes to the store of its step and of its run */
export function putStepProgress(repo: string, ticket: string, seq: number, step: string, p: StepProgressData) {
  useStepProgressStore.getState().put([stepKey(repo, ticket, seq, step), runKey(repo, ticket, seq)], p)
}

/** The stored value (events) unless the seed (a fetch) is newer. */
function newest(stored: StepProgressData | undefined, seed: StepProgressData | null | undefined): StepProgressData | null {
  if (!stored) return seed ?? null
  if (!seed) return stored
  // a seed of a later start is another step of the run (a card shows the run's latest); a later update is a refetch
  const t = (v: string | null) => Date.parse(v ?? '')
  const later = (a: string | null, b: string | null) => Number.isFinite(t(a)) && Number.isFinite(t(b)) && t(a) > t(b)
  return later(seed.running_since, stored.running_since) || later(seed.updated_at, stored.updated_at) ? seed : stored
}

export function useStepProgress(ticket: string, seq: number, step: string, seed: StepProgressData | null | undefined, enabled = true) {
  const repo = useOptionalRepoId()
  const stored = useStepProgressStore((s) => (repo && enabled ? s.byKey[stepKey(repo, ticket, seq, step)] : undefined))
  return enabled ? newest(stored, seed) : null
}

export function useRunProgress(ticket: string, seq: number, seed: StepProgressData | null | undefined, enabled = true) {
  const repo = useOptionalRepoId()
  const stored = useStepProgressStore((s) => (repo && enabled ? s.byKey[runKey(repo, ticket, seq)] : undefined))
  return enabled ? newest(stored, seed) : null
}
