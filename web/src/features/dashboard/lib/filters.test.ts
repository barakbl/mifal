import { describe, expect, it } from 'vitest'
import { boardOptions, emptyFilters, narrowBoards, parseFilters, parseSelection, selectionKey, toApiParams, toSearchParams, windowMs } from './filters'

const roundTrip = (qs: string) => toSearchParams(parseFilters(new URLSearchParams(qs))).toString()

describe('dashboard filters <-> URL', () => {
  it('an empty URL is the default 7d view and writes back to an empty URL', () => {
    const f = parseFilters(new URLSearchParams(''))
    expect(f).toEqual(emptyFilters())
    expect(toSearchParams(f).toString()).toBe('')
  })

  it('round-trips every field', () => {
    const qs = 'win=30d&repo=a&repo=b&board=default&board=docs&status=failed&kind=issue&q=login&reason=limit%3Arun_cost&run=a%3A12%3A2'
    const f = parseFilters(new URLSearchParams(qs))
    expect(f).toMatchObject({ win: '30d', repos: ['a', 'b'], boards: ['default', 'docs'], status: 'failed', kind: 'issue', q: 'login', reason: 'limit:run_cost', run: 'a:12:2' })
    expect(roundTrip(qs)).toBe(qs)
  })

  it('a custom range needs both valid ends in order, otherwise falls back to 7d', () => {
    const ok = 'win=custom&from=2026-01-01T00%3A00%3A00.000Z&to=2026-01-02T00%3A00%3A00.000Z'
    expect(parseFilters(new URLSearchParams(ok))).toMatchObject({ win: 'custom', from: '2026-01-01T00:00:00.000Z' })
    expect(roundTrip(ok)).toBe(ok)
    expect(parseFilters(new URLSearchParams('win=custom&from=2026-01-02&to=2026-01-01')).win).toBe('7d')
    expect(parseFilters(new URLSearchParams('win=custom')).win).toBe('7d')
    expect(parseFilters(new URLSearchParams('win=bogus')).win).toBe('7d')
  })

  it('builds API params: window to ISO, boards to workflow, tz, times rounded up to the minute', () => {
    const now = Date.parse('2026-03-10T12:00:41Z')
    const f = { ...emptyFilters(), win: '24h' as const, repos: ['a'], boards: ['default'], q: ' 12 ', status: 'failed' }
    const p = toApiParams(f, now, 'Europe/Paris')
    expect(p).toEqual({
      from: '2026-03-09T12:01:00.000Z', to: '2026-03-10T12:01:00.000Z', repo: ['a'], workflow: ['default'],
      status: 'failed', kind: undefined, q: '12', tz: 'Europe/Paris',
    })
    expect(toApiParams(emptyFilters(), now, 'UTC')).toMatchObject({ repo: undefined, workflow: undefined, q: undefined })
    expect(windowMs(emptyFilters(), 1_000_000_000).to - windowMs(emptyFilters(), 1_000_000_000).from).toBe(7 * 86_400_000)
  })

  it('boards narrow to the chosen repos', () => {
    const opts = [{ id: 'default', name: 'Dev', repos: ['a', 'b'] }, { id: 'docs', name: 'Docs', repos: ['b'] }]
    expect(boardOptions(opts, []).map((b) => b.id)).toEqual(['default', 'docs'])
    expect(boardOptions(opts, ['a']).map((b) => b.id)).toEqual(['default'])
    expect(narrowBoards(['default', 'docs'], opts, ['a'])).toEqual(['default'])
  })

  it('selection key round-trips', () => {
    expect(parseSelection(selectionKey('my-repo', '12', 3))).toEqual({ repo: 'my-repo', ticket: '12', seq: 3 })
    expect(parseSelection('nope')).toBeNull()
    expect(parseSelection(null)).toBeNull()
  })
})
