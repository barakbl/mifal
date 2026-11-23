import { describe, expect, it } from 'vitest'
import { commandRows, explorePath, profileBadge, sha7 } from './lib'
import { profile, profileView } from './testData'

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
