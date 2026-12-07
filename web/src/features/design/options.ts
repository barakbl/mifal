// Several options of a design: the plan's rounds, the parallel build budget and the rules for the directions (pure).
// The server enforces the same rules (design_build.py); this only keeps the person from sending what it would refuse.
import type { DirectionDraft, OptionsPlan, PlannedOption, StudioJob } from '@/lib/api/types'
import { BUILD_CAP_USD } from './versions'

/** Each of 2 or 3 parallel builds needs at least this much (server design_build.MIN_BUILD_CAP). */
export const MIN_BUILD_CAP_USD = 1
/** What the job that proposes the directions may cost at most (server design_build.DIRECTIONS_LIMITS). */
export const DIRECTIONS_CAP_USD = 0.5
export const MAX_OPTIONS = 3
export const DEFAULT_OPTIONS = 2

/** The options of the newest round: the ones that can be picked and changed. */
export function activeOptions(plan: OptionsPlan | undefined | null): PlannedOption[] {
  return plan?.rounds.find((r) => r.n === plan.current)?.options ?? []
}

/** The options of earlier rounds, newest round first: viewable only. */
export function earlierOptions(plan: OptionsPlan | undefined | null): PlannedOption[] {
  return (plan?.rounds ?? []).filter((r) => r.n !== plan?.current).sort((a, b) => b.n - a.n).flatMap((r) => r.options)
}

/** "A · Dense table" (or "Option A" when it has no name). */
export function optionLabel(o: Pick<PlannedOption, 'id' | 'name'>): string {
  return o.name ? `${o.id.toUpperCase()} · ${o.name}` : `Option ${o.id.toUpperCase()}`
}

/** The most one of `n` parallel builds may cost: an even share of what is left, never above the single build cap. */
export function perOptionCap(remaining: number, n: number): number {
  return Math.floor(Math.min(BUILD_CAP_USD, remaining / Math.max(1, n)) * 100) / 100
}

export function canAfford(remaining: number, n: number): boolean {
  return n <= 1 ? remaining > 0 : perOptionCap(remaining, n) >= MIN_BUILD_CAP_USD
}

/** What a start may hold back from the budget: `each` per option and `total` for all of them. */
export function estimate(remaining: number, n: number): { each: number; total: number } {
  const each = perOptionCap(remaining, n)
  return { each, total: Math.round(each * n * 100) / 100 }
}

const norm = (s: string) => s.toLowerCase().split(/\s+/).filter(Boolean).join(' ')

/** The same rule as the server: own names, and for 2 or 3 options a written direction that differs from the others. */
export function directionsValid(drafts: DirectionDraft[]): boolean {
  if (drafts.length < 1 || drafts.length > MAX_OPTIONS) return false
  const names = drafts.map((d) => norm(d.name))
  if (names.some((n) => !n) || new Set(names).size !== names.length) return false
  const texts = drafts.map((d) => norm(d.direction))
  if (drafts.length > 1 && texts.some((t) => !t)) return false
  const filled = texts.filter(Boolean)
  return new Set(filled).size === filled.length
}

/** The other built options of the active round: where an idea can be brought over from. */
export function bringChoices(
  plan: OptionsPlan | undefined | null, current: string, built: ReadonlySet<string>,
): { id: string; label: string }[] {
  return activeOptions(plan).filter((o) => o.id !== current && built.has(o.id)).map((o) => ({ id: o.id, label: `Option ${o.id.toUpperCase()}` }))
}

export type OptionJobState = 'building' | 'failed' | 'idle'

/** What the jobs say about one option: a running build / apply, or a last one that failed. */
export function optionJobState(jobs: StudioJob[], id: string): OptionJobState {
  const mine = jobs.filter((j) => j.option === id && (j.kind === 'build' || j.kind === 'apply'))
  if (mine.some((j) => j.status === 'running')) return 'building'
  return mine.length > 0 && mine[mine.length - 1].status === 'failed' ? 'failed' : 'idle'
}

export const failedJob = (jobs: StudioJob[], id: string): StudioJob | null => {
  const mine = jobs.filter((j) => j.option === id && (j.kind === 'build' || j.kind === 'apply'))
  const last = mine[mine.length - 1]
  return last && last.status === 'failed' ? last : null
}

/** A plan made from the studio's option list (while the plan loads, or when the plan call fails). */
export function planFromState(options: { id: string }[]): OptionsPlan | undefined {
  if (options.length === 0) return undefined
  return {
    rounds: [{ n: 1, brief_sha: '', options: options.map((o) => ({ id: o.id, name: '', direction: '', round: 1 })) }],
    current: 1, picked: options.length === 1 ? options[0].id : null, brief_changed: false, build_cap_usd: BUILD_CAP_USD,
  }
}
