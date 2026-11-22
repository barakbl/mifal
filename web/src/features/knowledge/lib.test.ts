import { describe, expect, it } from 'vitest'
import { applyPatch, commandRows, explorePath, groupItems, isTypingTarget, profileBadge, recount, sha7, sourceLabel, sourcePath, tabOf } from './lib'
import { item, profile, profileView } from './testData'

describe('tabOf / groupItems', () => {
  it('routes by status and destination', () => {
    expect(tabOf(item({ status: 'pending' }))).toBe('pending')
    expect(tabOf(item({ status: 'failed', destination: 'memory' }))).toBe('pending')
    expect(tabOf(item({ status: 'approved', destination: 'claude_md' }))).toBe('claude_md')
    expect(tabOf(item({ status: 'applied' }))).toBe('history')
    expect(tabOf(item({ status: 'rejected' }))).toBe('history')
  })
  it('groups and keeps order', () => {
    const g = groupItems([item({ id: 'a' }), item({ id: 'b', status: 'approved' }), item({ id: 'c', status: 'rejected' }), item({ id: 'd' })])
    expect(g.pending.map((i) => i.id)).toEqual(['a', 'd'])
    expect(g.claude_md.map((i) => i.id)).toEqual(['b'])
    expect(g.history.map((i) => i.id)).toEqual(['c'])
  })
})

describe('helpers', () => {
  it('applyPatch keeps unrelated fields and can clear the section', () => {
    expect(applyPatch(item(), { title: 'New' })).toMatchObject({ title: 'New', section: 'Testing' })
    expect(applyPatch(item(), { section: null }).section).toBeNull()
  })
  it('recount derives counts from items', () => {
    expect(recount([item(), item({ id: 'b', status: 'approved' })], { pending: 9, approved: 9, applied: 3 })).toEqual({ pending: 1, approved: 1, applied: 3 })
  })
  it('builds run paths and labels', () => {
    const s = item().source!
    expect(sourcePath('web', { ...s, step: null })).toBe('/r/web/runs/174/1')
    expect(sourcePath('web', { ...s, step: '03-coder' })).toBe('/r/web/runs/174/1#step-03-coder')
    expect(sourceLabel(s)).toBe('#174 · run 1 · Coder')
    expect(sourceLabel({ ...s, ticket: 'explore', seq: 3, node_name: null })).toBe('Explore run 3')
  })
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
  it('sha7 and typing targets', () => {
    expect(sha7('abcdef1234')).toBe('abcdef1')
    expect(sha7(null)).toBeNull()
    expect(isTypingTarget(document.createElement('input'))).toBe(true)
    expect(isTypingTarget(document.createElement('textarea'))).toBe(true)
    expect(isTypingTarget(document.createElement('button'))).toBe(false)
  })
})
