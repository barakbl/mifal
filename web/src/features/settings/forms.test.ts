import { describe, expect, it } from 'vitest'
import type { RepoSettings } from '@/lib/api/types'
import { fromRepoForm, toRepoForm, validateRepo } from './forms'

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

  it('inherits (null) when the repo never set it, and round-trips on and off', () => {
    expect(toRepoForm(base).reuse_agent_tests).toBe('__inherit')
    expect(fromRepoForm(toRepoForm(base), base).reuse_agent_tests).toBeNull()
    const on = { ...base, reuse_agent_tests: true } as RepoSettings
    expect(toRepoForm(on).reuse_agent_tests).toBe('on')
    expect(fromRepoForm(toRepoForm(on), on).reuse_agent_tests).toBe(true)
    expect(fromRepoForm({ ...toRepoForm(on), reuse_agent_tests: '__inherit' }, on).reuse_agent_tests).toBeNull()
  })
})

describe('web_access in the repo form', () => {
  const base = { limits: {} } as RepoSettings

  it('round-trips hosts and roles', () => {
    const o = { ...base, web_access: { domains: ['example.org', '*.mako.co.il'], roles: ['coder'] } } as RepoSettings
    const form = toRepoForm(o)
    expect(form.web_domains).toBe('example.org, *.mako.co.il')
    expect(form.web_planner).toBe('off')
    expect(fromRepoForm(form, o).web_access).toEqual({ domains: ['example.org', '*.mako.co.il'], roles: ['coder'] })
  })

  it('reads commas, spaces and lines, lowercases and drops duplicates', () => {
    const form = { ...toRepoForm(base), web_domains: 'Example.org,\nexample.org  b.example.org' }
    expect(fromRepoForm(form, base).web_access?.domains).toEqual(['example.org', 'b.example.org'])
  })

  it('rejects a value that is not a host', () => {
    const form = { ...toRepoForm(base), web_domains: 'https://example.org/x' }
    expect(validateRepo(form).web_domains).toMatch(/not a host/)
  })

  it('leaves the key alone when the form has no row', () => {
    const { web_domains: _drop, ...form } = toRepoForm(base)
    expect(fromRepoForm(form, base).web_access).toBeUndefined()
  })
})
