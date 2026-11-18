import { describe, expect, it } from 'vitest'
import { trace } from '../fixtures'
import { filterCounts, filterItems, formatBytes, groupTrace, mergeEntries, relTime, resultStats, toolKind, toolPreview } from './trace'

describe('groupTrace', () => {
  const items = groupTrace(trace)
  it('attaches each tool_result under its tool_use', () => {
    const tools = items.filter((i) => i.type === 'tool')
    expect(tools).toHaveLength(4)
    expect(tools.map((t) => t.type === 'tool' && t.result?.tool_use_id)).toEqual(['tu1', 'tu2', 'tu3', 'tu4'])
    expect(items.some((i) => i.type === 'entry' && i.entry.kind === 'tool_result')).toBe(false)
  })
  it('keeps orphan results and unfinished calls', () => {
    const orphan = groupTrace([{ ...trace[4], tool_use_id: 'zzz' }, trace[3]])
    expect(orphan[0]).toMatchObject({ type: 'entry' })
    expect(orphan[1]).toMatchObject({ type: 'tool', result: null })
  })
})

describe('filters', () => {
  const items = groupTrace(trace)
  it('counts per filter', () => {
    expect(filterCounts(items)).toEqual({ all: 9, messages: 4, tools: 4, errors: 2 })
  })
  it('tools only', () => expect(filterItems(items, 'tools', '').every((i) => i.type === 'tool')).toBe(true))
  it('errors include failed tool results and error entries', () => {
    const errs = filterItems(items, 'errors', '')
    expect(errs).toHaveLength(2)
  })
  it('searches tool input and output', () => {
    expect(filterItems(items, 'all', 'decode_cursor')).toHaveLength(1)
    expect(filterItems(items, 'all', 'FAILED test_cursor')).toHaveLength(1)
    expect(filterItems(items, 'messages', 'cursor validation')).toHaveLength(1)
  })
})

describe('helpers', () => {
  it('mergeEntries dedupes by seq and orders', () => {
    const m = mergeEntries(trace.slice(0, 3), [trace[2], trace[1], trace[5]])
    expect(m.map((e) => e.seq)).toEqual([0, 1, 2, 5])
  })
  it('toolPreview picks the useful field', () => {
    expect(toolPreview('Read', { file_path: 'a/b.ts' })).toBe('a/b.ts')
    expect(toolPreview('Bash', { command: 'ls -la\necho hi' })).toBe('ls -la')
    expect(toolPreview('Grep', { pattern: 'foo', path: 'src' })).toBe('foo  in src')
    expect(toolPreview('Glob', { pattern: '**/*.ts' })).toBe('**/*.ts')
    expect(toolPreview('Mystery', { n: 1, q: 'hello' })).toBe('hello')
    expect(toolPreview('Read', null)).toBe('')
  })
  it('toolKind maps names to icons', () => {
    expect(['Read', 'Edit', 'Write', 'Bash', 'Grep', 'Glob', 'WebFetch'].map(toolKind)).toEqual(['read', 'edit', 'write', 'bash', 'grep', 'glob', 'other'])
  })
  it('resultStats is lenient', () => {
    expect(resultStats(trace[12])).toMatchObject({ cost: 0.18, input: 9000, output: 1200, turns: 5, stop: 'end_turn' })
  })
  it('formats bytes and relative times', () => {
    expect(formatBytes(12_288)).toBe('12 KB')
    expect(formatBytes(55_296)).toBe('54 KB')
    expect(relTime(trace[3].ts, trace[0].ts)).toBe('+4.0s')
  })
})
