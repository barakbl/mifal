// Pure helpers for the Context tab (#714, docs/context.md).
import type { ContextReport, ContextWarning, HiddenItem } from '@/lib/api/types'

/** A hidden item (a skill, a command, an MCP listing) costs about this many tokens in the session's listing. A fixed rate, shown as an estimate. */
export const TOKENS_PER_HIDDEN_ITEM = 40

export interface Segment {
  key: string
  label: string
  tokens: number
  kind: 'preset' | 'personal' | 'section'
  /** the prompt section this segment is (clicking it jumps to the Prompt tab) */
  sectionId?: string
  cut?: boolean
}

export const personalItems = (r: ContextReport): HiddenItem[] => r.hidden.filter((h) => h.origin === 'personal')

/** The starting context as one stacked bar: the system preset and tools, the personal items, then each prompt section. */
export function startingSegments(r: ContextReport): Segment[] {
  const overhead = r.overhead_tokens ?? 0
  const personal = Math.min(personalItems(r).length * TOKENS_PER_HIDDEN_ITEM, overhead)
  const out: Segment[] = []
  if (overhead - personal > 0) out.push({ key: 'preset', label: 'System preset, tools and MCP', tokens: overhead - personal, kind: 'preset' })
  if (personal > 0) out.push({ key: 'personal', label: 'Personal setup', tokens: personal, kind: 'personal' })
  for (const s of r.sections) out.push({ key: s.id, label: s.title, tokens: s.tokens, kind: 'section', sectionId: s.id, cut: s.cut })
  return out
}

/** Where a section starts in the prompt text, as a fraction (sections are in prompt order and add up to its length). */
export function sectionOffset(r: ContextReport, sectionId: string): number {
  let before = 0
  for (const s of r.sections) {
    if (s.id === sectionId) return r.prompt_chars > 0 ? before / r.prompt_chars : 0
    before += s.chars
  }
  return 0
}

export interface ChartPoint { x: number; y: number; turn: number; context: number; compaction: boolean }

/** The growth line in a `w` by `h` box (y grows downward). */
export function chartPoints(r: ContextReport, w = 100, h = 40): ChartPoint[] {
  const max = Math.max(...r.turns.map((t) => t.context), 1)
  const n = r.turns.length
  return r.turns.map((t, i) => ({
    x: n === 1 ? w / 2 : (i / (n - 1)) * w,
    y: h - 2 - (t.context / max) * (h - 6),
    turn: t.turn,
    context: t.context,
    compaction: t.compaction,
  }))
}

export const warningLabel = (w: ContextWarning): string => (w.code === 'personal_setup' ? 'Personal setup' : w.code === 'prompt_large' ? 'Large prompt' : 'Section grew')

export function formatK(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`
  if (n >= 10_000) return `${Math.round(n / 1000)}k`
  if (n >= 1000) return `${(n / 1000).toFixed(1)}k`
  return String(n)
}
