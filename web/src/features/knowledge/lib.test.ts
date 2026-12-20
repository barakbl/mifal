import { describe, expect, it } from 'vitest'
import type { BrainNote } from '@/lib/api/types'
import { commandRows, explorePath, filterNotes, NOT_CLASSIFIED, profileBadge, recheckLabel, sha7, sortNotes } from './lib'
import { bnote, profile, profileView } from './testData'

describe('helpers', () => {
  it('explorePath uses the explore run', () => {
    expect(explorePath('web', profileView())).toBeNull()
    expect(explorePath('web', profileView({ explore_run: { ticket: 'explore', seq: 4, from_step: null } }))).toBe('/r/web/runs/explore/4')
  })
  it('profileBadge: checking wins, then status, then none', () => {
    expect(profileBadge(profileView({ verifying: true })).label).toBe('Checking…')
    expect(profileBadge(profileView()).label).toBe('Verified')
    expect(profileBadge(profileView({ profile: profile({ status: 'partial' }) })).label).toBe('Partial')
    expect(profileBadge(profileView({ profile: profile({ status: 'unverified' }) })).label).toBe('Not verified')
    expect(profileBadge(profileView({ profile: null })).kind).toBe('none')
  })
  it('commandRows lists install and every kind, null when missing', () => {
    const rows = commandRows(profile())
    expect(rows.map((r) => r.key)).toEqual(['install', 'test', 'lint', 'typecheck', 'build'])
    expect(rows.find((r) => r.key === 'build')!.command).toBeNull()
  })
  it('sha7', () => {
    expect(sha7('abcdef1234')).toBe('abcdef1')
    expect(sha7(null)).toBeNull()
  })
})

describe('note list sort and filter', () => {
  const n = (title: string, over: Partial<BrainNote>) => bnote({ id: title, title, ...over })
  const a = n('A', { shown: 1, opened: 0, delivered: 0, last_used: null })
  const b = n('B', { shown: 3, opened: 2, delivered: 30, last_used: '2026-11-30T10:00:00Z' })
  const c = n('C', { shown: 3, opened: 1, delivered: 10, last_used: '2026-12-01T10:00:00Z' })
  const titles = (l: BrainNote[]) => l.map((x) => x.title).join('')

  it('sorts by a number, with the title as the tie-break, and never-used notes oldest', () => {
    expect(titles(sortNotes([c, a, b], 'shown', 'desc'))).toBe('BCA')
    expect(titles(sortNotes([c, a, b], 'delivered', 'asc'))).toBe('ACB')
    expect(titles(sortNotes([b, a, c], 'last_used', 'desc'))).toBe('CBA')
    expect(titles(sortNotes([c, a, b], 'title', 'desc'))).toBe('CBA')
  })

  it('does not change the input', () => {
    const list = [c, a, b]
    sortNotes(list, 'delivered', 'desc')
    expect(titles(list)).toBe('CAB')
  })

  it('filters by text and to never opened', () => {
    expect(titles(filterNotes([a, b, c], '', true))).toBe('A')
    expect(titles(filterNotes([a, b, c], 'b', false))).toBe('B')
    expect(titles(filterNotes([a, b, c], '', false))).toBe('ABC')
  })

  it('filters by kind, and the kind is part of the text match', () => {
    const k = [{ ...a, kind: 'decision' }, { ...b, kind: 'environment' }, { ...c, kind: '' }]
    expect(titles(filterNotes(k, '', false, 'environment'))).toBe('B')
    expect(titles(filterNotes(k, '', false, ''))).toBe('ABC')
    expect(titles(filterNotes(k, 'decision', false))).toBe('A')
    expect(titles(filterNotes(k, '', true, 'environment'))).toBe('')
  })
})

describe('recheckLabel', () => {
  it('shows the day of the last confirmation, or the pending re-check', () => {
    expect(recheckLabel({ last_confirmed: '2026-12-01', recheck_pending: false })).toBe('Confirmed on 2026-12-01')
    expect(recheckLabel({ last_confirmed: '2026-12-01', recheck_pending: true })).toBe('Re-check pending')
    expect(recheckLabel({ last_confirmed: null, recheck_pending: false })).toBeNull()
    expect(recheckLabel({})).toBeNull()
  })
})

describe('filterNotes: not classified (#769)', () => {
  it('matches notes without a kind for the "no kind" choice', () => {
    const notes = [bnote({ id: 'a', kind: 'decision' }), bnote({ id: 'b', kind: '' }), bnote({ id: 'c' })]
    expect(filterNotes(notes, '', false, NOT_CLASSIFIED).map((n) => n.id)).toEqual(['b', 'c'])
    expect(filterNotes(notes, '', false, 'decision').map((n) => n.id)).toEqual(['a'])
  })
})
