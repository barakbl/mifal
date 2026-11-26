// KPI deltas and formatting. A delta compares the current window with the previous one; whether "up" is good depends
// on the metric (lower cost is good).
import type { DashKpiWindow, TokenUsage } from '@/lib/api/types'

export type Direction = 'up' | 'down' | 'flat' | 'new' | 'none'
export type Tone = 'good' | 'bad' | 'neutral'
export interface Delta { dir: Direction; tone: Tone; pct: number | null; text: string }

const NONE: Delta = { dir: 'none', tone: 'neutral', pct: null, text: '—' }

/** Relative change. A previous value of 0 with a current > 0 reads "new". null = no data. */
export function delta(cur: number | null, prev: number | null, goodWhen: 'up' | 'down'): Delta {
  if (cur == null || prev == null) return NONE
  if (prev === 0) return cur === 0 ? { dir: 'flat', tone: 'neutral', pct: 0, text: '0%' } : { dir: 'new', tone: 'neutral', pct: null, text: 'new' }
  const pct = ((cur - prev) / Math.abs(prev)) * 100
  if (Math.abs(pct) < 0.5) return { dir: 'flat', tone: 'neutral', pct: 0, text: '0%' }
  const dir: Direction = pct > 0 ? 'up' : 'down'
  const abs = Math.abs(pct)
  return { dir, tone: dir === goodWhen ? 'good' : 'bad', pct, text: `${abs >= 10 ? Math.round(abs) : abs.toFixed(1)}%` }
}

/** Percentage metrics change in points, not relative percent. */
export function deltaPoints(cur: number | null, prev: number | null, goodWhen: 'up' | 'down'): Delta {
  if (cur == null || prev == null) return NONE
  const d = cur - prev
  if (Math.abs(d) < 0.5) return { dir: 'flat', tone: 'neutral', pct: 0, text: '0 pt' }
  const dir: Direction = d > 0 ? 'up' : 'down'
  return { dir, tone: dir === goodWhen ? 'good' : 'bad', pct: d, text: `${Math.abs(Math.round(d))} pt` }
}

export function deltaLabel(d: Delta, what: string): string {
  if (d.dir === 'none') return `${what}: no previous data`
  if (d.dir === 'new') return `${what}: new, nothing in the previous window`
  if (d.dir === 'flat') return `${what}: unchanged against the previous window`
  return `${what}: ${d.dir} ${d.text} against the previous window, ${d.tone === 'good' ? 'better' : 'worse'}`
}

export const formatPct = (v: number | null | undefined) => (v == null ? '—' : `${Math.round(v)}%`)

export function successBreakdown(k: Pick<DashKpiWindow, 'succeeded' | 'failed' | 'cancelled'>): string {
  return `✓ ${k.succeeded} succeeded · ✕ ${k.failed} failed · ⊘ ${k.cancelled} cancelled`
}

export const totalTokens = (t: TokenUsage) => t.input + t.output + t.cache_read + t.cache_write

export interface TokenShare { key: 'input' | 'output' | 'cache_write' | 'cache_read'; label: string; value: number; pct: number }
/** The four token kinds with their share of the total (all 0 when there are no tokens). */
export function tokenSplit(t: TokenUsage): TokenShare[] {
  const total = totalTokens(t)
  const rows: [TokenShare['key'], string, number][] = [
    ['input', 'Input', t.input], ['output', 'Output', t.output], ['cache_write', 'Cache write', t.cache_write], ['cache_read', 'Cache read', t.cache_read],
  ]
  return rows.map(([key, label, value]) => ({ key, label, value, pct: total ? (value / total) * 100 : 0 }))
}
