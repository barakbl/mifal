import { describe, expect, it } from 'vitest'
import type { RepoSettings } from '@/lib/api/types'
import { fromRepoForm, toRepoForm } from './forms'

describe('merge_tests in the repo form', () => {
  const base = { merge_tests: null, limits: {} } as RepoSettings

  it('round-trips an override', () => {
    const form = toRepoForm({ ...base, merge_tests: 'ci' })
    expect(form.merge_tests).toBe('ci')
    expect(fromRepoForm(form, base).merge_tests).toBe('ci')
  })

  it('inherits when unset', () => {
    expect(fromRepoForm(toRepoForm(base), base).merge_tests).toBeNull()
  })
})

describe('reuse_agent_tests in the repo form', () => {
  const base = { limits: {} } as RepoSettings

  it('keeps an off value set in config.yaml on save', () => {
    const off = { ...base, reuse_agent_tests: false } as RepoSettings
    expect(fromRepoForm(toRepoForm(off), off).reuse_agent_tests).toBe(false)
  })

  it('leaves it unset when the repo never set it', () => {
    expect(fromRepoForm(toRepoForm(base), base).reuse_agent_tests).toBeUndefined()
  })
})
