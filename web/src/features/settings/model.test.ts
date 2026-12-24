import { describe, expect, it } from 'vitest'
import type { RuntimeSettings } from '@/lib/api/types'
import { CUSTOM_MODEL, isDirty, toForm, toSettings, validate } from './model'

const base: RuntimeSettings = {
  repo: null,
  base_branch: null,
  poll_interval_s: 30,
  max_concurrent: 3,
  default_model: 'claude-sonnet-5-5',
  default_effort: null,
  limits: { agent_timeout_s: 1200, agent_max_turns: 60, check_timeout_s: 600, run_max_cost_usd: 5, run_max_duration_s: 7200, agent_extensions: 2 },
}

describe('unit conversion', () => {
  it('shows minutes and hours', () => {
    const f = toForm(base)
    expect(f.agent_timeout_min).toBe('20')
    expect(f.check_timeout_min).toBe('10')
    expect(f.run_max_duration_h).toBe('2')
    expect(f.repo).toBe('')
  })
  it('converts back to seconds', () => {
    const f = { ...toForm(base), agent_timeout_min: '30', run_max_duration_h: '1.5', check_timeout_min: '0.5' }
    const s = toSettings(f, base)
    expect(s.limits.agent_timeout_s).toBe(1800)
    expect(s.limits.run_max_duration_s).toBe(5400)
    expect(s.limits.check_timeout_s).toBe(30)
  })
  it('does not drift untouched values', () => {
    const odd = { ...base, limits: { ...base.limits, run_max_duration_s: 61, agent_timeout_s: 45 } }
    const s = toSettings(toForm(odd), odd)
    expect(s.limits.run_max_duration_s).toBe(61)
    expect(s.limits.agent_timeout_s).toBe(45)
  })
  it('maps empty strings to null and custom models', () => {
    const f = { ...toForm(base), repo: ' acme/web ', base_branch: '', model_choice: CUSTOM_MODEL, custom_model: ' my-model ' }
    const s = toSettings(f, base)
    expect(s.repo).toBe('acme/web')
    expect(s.base_branch).toBeNull()
    expect(s.default_model).toBe('my-model')
    expect(toForm({ ...base, default_model: 'other-model' })).toMatchObject({ model_choice: CUSTOM_MODEL, custom_model: 'other-model' })
  })
})

describe('dirty tracking', () => {
  it('is clean for the initial form and ignores a hidden custom model', () => {
    const f = toForm(base)
    expect(isDirty(f, f)).toBe(false)
    expect(isDirty({ ...f, custom_model: 'junk' }, f)).toBe(false)
    expect(isDirty({ ...f, max_concurrent: '4' }, f)).toBe(true)
  })
})

describe('validate', () => {
  const ok = toForm(base)
  it('accepts the defaults', () => expect(validate(ok)).toEqual({}))
  it('mirrors server bounds', () => {
    expect(validate({ ...ok, poll_interval_s: '4' }).poll_interval_s).toBeTruthy()
    expect(validate({ ...ok, poll_interval_s: '3601' }).poll_interval_s).toBeTruthy()
    expect(validate({ ...ok, poll_interval_s: '5' }).poll_interval_s).toBeUndefined()
    expect(validate({ ...ok, poll_interval_s: '7.5' }).poll_interval_s).toBeTruthy()
    expect(validate({ ...ok, max_concurrent: '0' }).max_concurrent).toBeTruthy()
    expect(validate({ ...ok, max_concurrent: '11' }).max_concurrent).toBeTruthy()
    expect(validate({ ...ok, agent_max_turns: '1001' }).agent_max_turns).toBeTruthy()
    expect(validate({ ...ok, agent_timeout_min: '0.4' }).agent_timeout_min).toBeTruthy()
    expect(validate({ ...ok, agent_timeout_min: '0.5' }).agent_timeout_min).toBeUndefined()
    expect(validate({ ...ok, check_timeout_min: '1441' }).check_timeout_min).toBeTruthy()
    expect(validate({ ...ok, run_max_duration_h: '169' }).run_max_duration_h).toBeTruthy()
    expect(validate({ ...ok, run_max_cost_usd: '0' }).run_max_cost_usd).toBeTruthy()
    expect(validate({ ...ok, run_max_cost_usd: '1000' }).run_max_cost_usd).toBeUndefined()
    expect(validate({ ...ok, run_max_cost_usd: '' }).run_max_cost_usd).toBeTruthy()
  })
  it('validates repo, branch and custom model', () => {
    expect(validate({ ...ok, repo: 'nope' }).repo).toBeTruthy()
    expect(validate({ ...ok, repo: 'acme/web.site' }).repo).toBeUndefined()
    expect(validate({ ...ok, base_branch: 'a b' }).base_branch).toBeTruthy()
    expect(validate({ ...ok, model_choice: CUSTOM_MODEL, custom_model: '' }).custom_model).toBeTruthy()
  })
})
