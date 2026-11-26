// Pure helpers for the trace view: pairing tool results with tool calls, filtering, previews.
import type { TraceEntry } from '@/lib/api/types'

export type TraceItem =
  | { type: 'tool'; use: TraceEntry; result: TraceEntry | null }
  | { type: 'entry'; entry: TraceEntry }

export type TraceFilter = 'all' | 'messages' | 'tools' | 'errors'

/** Merge new entries into the list, dedupe by seq, keep ordered. */
export function mergeEntries(existing: TraceEntry[], incoming: TraceEntry[]): TraceEntry[] {
  if (incoming.length === 0) return existing
  const bySeq = new Map<number, TraceEntry>()
  for (const e of existing) bySeq.set(e.seq, e)
  for (const e of incoming) bySeq.set(e.seq, e)
  return [...bySeq.values()].sort((a, b) => a.seq - b.seq)
}

/** Attach each tool_result under its tool_use (by tool_use_id). Orphan results stay standalone. */
export function groupTrace(entries: TraceEntry[]): TraceItem[] {
  const uses = new Map<string, Extract<TraceItem, { type: 'tool' }>>()
  const out: TraceItem[] = []
  for (const e of entries) {
    if (e.kind === 'tool_use') {
      const item: Extract<TraceItem, { type: 'tool' }> = { type: 'tool', use: e, result: null }
      if (e.tool_use_id) uses.set(e.tool_use_id, item)
      out.push(item)
    } else if (e.kind === 'tool_result') {
      const owner = e.tool_use_id ? uses.get(e.tool_use_id) : undefined
      if (owner && !owner.result) owner.result = e
      else out.push({ type: 'entry', entry: e })
    } else {
      out.push({ type: 'entry', entry: e })
    }
  }
  return out
}

const isErrorItem = (i: TraceItem) =>
  i.type === 'tool'
    ? i.result?.is_error === true
    : i.entry.kind === 'error' || i.entry.kind === 'limit' || (i.entry.kind === 'tool_result' && i.entry.is_error === true)

export function itemText(i: TraceItem): string {
  if (i.type === 'tool') {
    return [i.use.id ?? '', i.use.tool, i.use.input ? JSON.stringify(i.use.input) : '', i.result?.text ?? ''].join(' ')
  }
  const e = i.entry
  return [e.kind, e.id ?? '', e.text ?? '', e.tool ?? '', e.input ? JSON.stringify(e.input) : ''].join(' ')
}

export function filterItems(items: TraceItem[], filter: TraceFilter, query: string): TraceItem[] {
  const q = query.trim().toLowerCase()
  return items.filter((i) => {
    if (filter === 'tools' && i.type !== 'tool' && !(i.type === 'entry' && i.entry.kind === 'tool_result')) return false
    if (filter === 'errors' && !isErrorItem(i)) return false
    if (filter === 'messages') {
      if (i.type === 'tool') return false
      if (!['prompt', 'text', 'thinking', 'result'].includes(i.entry.kind)) return false
    }
    if (q && !itemText(i).toLowerCase().includes(q)) return false
    return true
  })
}

export function filterCounts(items: TraceItem[]): Record<TraceFilter, number> {
  return {
    all: items.length,
    messages: filterItems(items, 'messages', '').length,
    tools: filterItems(items, 'tools', '').length,
    errors: filterItems(items, 'errors', '').length,
  }
}

const str = (v: unknown): string | null => (typeof v === 'string' && v ? v : null)

/** One-line preview of a tool call's input: path, command, pattern… */
export function toolPreview(tool: string | null, input: Record<string, unknown> | null): string {
  if (!input) return ''
  const first = (...keys: string[]) => {
    for (const k of keys) {
      const v = str(input[k])
      if (v) return v
    }
    return null
  }
  let p: string | null
  switch (tool) {
    case 'Read': case 'Edit': case 'Write': case 'MultiEdit': case 'NotebookEdit':
      p = first('file_path', 'path', 'notebook_path'); break
    case 'Bash':
      p = first('command'); break
    case 'Grep': {
      const pat = first('pattern')
      const where = first('path', 'glob')
      p = pat ? (where ? `${pat}  in ${where}` : pat) : null
      break
    }
    case 'Glob':
      p = first('pattern'); break
    default:
      p = first('file_path', 'path', 'command', 'pattern', 'query', 'url', 'description')
      if (!p) {
        const anyStr = Object.values(input).find((v) => typeof v === 'string' && v)
        p = typeof anyStr === 'string' ? anyStr : null
      }
  }
  return (p ?? '').split('\n')[0].slice(0, 300)
}

export type ToolKind = 'read' | 'edit' | 'write' | 'bash' | 'grep' | 'glob' | 'other'
export function toolKind(tool: string | null): ToolKind {
  switch (tool) {
    case 'Read': return 'read'
    case 'Edit': case 'MultiEdit': case 'NotebookEdit': return 'edit'
    case 'Write': return 'write'
    case 'Bash': return 'bash'
    case 'Grep': return 'grep'
    case 'Glob': return 'glob'
    default: return 'other'
  }
}

/** Lenient read of a `result` entry's data (key names are not fixed by the contract). */
export function resultStats(e: TraceEntry): { cost: number | null; input: number | null; output: number | null; turns: number | null; stop: string | null } {
  const d = (e.data ?? {}) as Record<string, unknown>
  const num = (...keys: string[]) => {
    for (const k of keys) if (typeof d[k] === 'number') return d[k] as number
    return null
  }
  const usage = (d.usage ?? d.tokens ?? {}) as Record<string, unknown>
  const un = (k: string) => (typeof usage[k] === 'number' ? (usage[k] as number) : null)
  return {
    cost: num('cost_usd', 'total_cost_usd', 'cost'),
    input: un('input') ?? un('input_tokens') ?? num('input_tokens'),
    output: un('output') ?? un('output_tokens') ?? num('output_tokens'),
    turns: num('num_turns', 'turns'),
    stop: str(d.stop_reason) ?? str(d.subtype) ?? e.text,
  }
}

export function formatBytes(n: number | null | undefined): string {
  if (n == null) return ''
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(n < 10 * 1024 ? 1 : 0)} KB`
  return `${(n / 1024 / 1024).toFixed(1)} MB`
}

/** "+12.3s" relative to the step start. */
export function relTime(ts: string, start: string | null | undefined): string {
  const a = Date.parse(ts)
  const b = start ? Date.parse(start) : NaN
  if (Number.isNaN(a) || Number.isNaN(b)) return ''
  const d = Math.max(0, a - b) / 1000
  if (d < 60) return `+${d.toFixed(1)}s`
  const m = Math.floor(d / 60)
  return `+${m}m${String(Math.floor(d % 60)).padStart(2, '0')}s`
}
