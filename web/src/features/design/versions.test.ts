import { describe, expect, it } from 'vitest'
import { compareDefault, latestVersion, sortVersions, versionLabel } from './versions'

describe('versions', () => {
  it('sorts numerically, not as text', () => {
    expect(sortVersions(['v10', 'v2', 'v1'])).toEqual(['v1', 'v2', 'v10'])
    expect(latestVersion(['v2', 'v10', 'v9'])).toBe('v10')
    expect(latestVersion([])).toBeNull()
  })

  it('compares the latest with the one before it, and needs two versions', () => {
    expect(compareDefault(['v1'])).toBeNull()
    expect(compareDefault(['v3', 'v1', 'v2'])).toEqual(['v2', 'v3'])
  })

  it('labels how a version came to be', () => {
    expect(versionLabel({ id: 'v1', kind: 'build', from_version: null })).toBe('v1 · built')
    expect(versionLabel({ id: 'v2', kind: 'apply', from_version: 'v1' })).toBe('v2 · changes applied')
    expect(versionLabel({ id: 'v3', kind: 'restore', from_version: 'v1' })).toBe('v3 · restored from v1')
  })
})
