import { describe, expect, it } from 'vitest'
import type { OptionsPlan, StudioJob } from '@/lib/api/types'
import {
  activeOptions, bringChoices, canAfford, directionsValid, earlierOptions, estimate, optionJobState, optionLabel, perOptionCap,
} from './options'

const plan: OptionsPlan = {
  rounds: [
    { n: 1, brief_sha: 'x', options: [{ id: 'a', name: 'Dense table', direction: '', round: 1 }, { id: 'b', name: '', direction: '', round: 1 }] },
    { n: 2, brief_sha: 'y', options: [{ id: 'c', name: 'Wizard', direction: '', round: 2 }, { id: 'd', name: 'Cards', direction: '', round: 2 }] },
  ],
  current: 2, picked: null, brief_changed: false, build_cap_usd: 5,
}
const j = (over: Partial<StudioJob>): StudioJob => ({
  id: 'j1', kind: 'build', status: 'running', model: null, started_at: '', ended_at: null, duration_ms: null, cost_usd: 0, cap_usd: 5,
  num_turns: null, prompt_file: null, output_file: null, error: null, option: 'a', version: 'v1', ...over,
})

describe('options', () => {
  it('splits the rounds into the active one and the earlier ones', () => {
    expect(activeOptions(plan).map((o) => o.id)).toEqual(['c', 'd'])
    expect(earlierOptions(plan).map((o) => o.id)).toEqual(['a', 'b'])
    expect(activeOptions(undefined)).toEqual([])
  })
  it('labels an option with its name when it has one', () => {
    expect(optionLabel({ id: 'a', name: 'Dense table' })).toBe('A · Dense table')
    expect(optionLabel({ id: 'b', name: '' })).toBe('Option B')
  })
  it('shares the budget between parallel builds, never above the single cap', () => {
    expect(perOptionCap(100, 3)).toBe(5)
    expect(perOptionCap(10, 3)).toBe(3.33)
    expect(estimate(10, 3)).toEqual({ each: 3.33, total: 9.99 })
    expect(canAfford(2.9, 3)).toBe(false)
    expect(canAfford(3, 3)).toBe(true)
    expect(canAfford(0.5, 1)).toBe(true)
    expect(canAfford(0, 1)).toBe(false)
  })
  it('wants distinct names and, for several options, distinct written directions', () => {
    const d = (name: string, direction: string) => ({ name, direction })
    expect(directionsValid([d('A', 'x'), d('B', 'y')])).toBe(true)
    expect(directionsValid([d('A', 'x'), d(' a ', 'y')])).toBe(false)
    expect(directionsValid([d('A', 'Same  thing'), d('B', 'same thing')])).toBe(false)
    expect(directionsValid([d('A', 'x'), d('B', '')])).toBe(false)
    expect(directionsValid([d('Only', '')])).toBe(true)
    expect(directionsValid([])).toBe(false)
    expect(directionsValid([d('1', 'a'), d('2', 'b'), d('3', 'c'), d('4', 'd')])).toBe(false)
  })
  it('offers the other built options of the active round to bring an idea from', () => {
    expect(bringChoices(plan, 'c', new Set(['c', 'd', 'a']))).toEqual([{ id: 'd', label: 'D · Cards' }])
    expect(bringChoices(plan, 'c', new Set(['c']))).toEqual([])
  })
  it('reads an option\'s state from its jobs', () => {
    expect(optionJobState([j({})], 'a')).toBe('building')
    expect(optionJobState([j({ status: 'failed' })], 'a')).toBe('failed')
    expect(optionJobState([j({ status: 'failed' }), j({ id: 'j2', status: 'succeeded' })], 'a')).toBe('idle')
    expect(optionJobState([j({ kind: 'chat' })], 'a')).toBe('idle')
    expect(optionJobState([j({})], 'b')).toBe('idle')
  })
})
