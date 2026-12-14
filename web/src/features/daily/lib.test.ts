import { describe, expect, it } from 'vitest'
import type { DailyState } from '@/lib/api/types'
import { agentStatuses } from './lib'
import { entry, participant } from './testData'

const state: DailyState = { status: 'running', speaking: null, waiting_for: [], present: 1 }

describe('agentStatuses', () => {
  it('marks only the participant whose ticket reported when two share an agent', () => {
    const ps = [participant('a', 'Coder', 1), participant('b', 'Coder', 2)]
    const out = agentStatuses(ps, [entry(1, { kind: 'agent_report', speaker: 'Coder', ticket: 1 })], state)
    expect(out.get('a')).toBe('reported')
    expect(out.get('b')).toBe('later')
  })

  it('matches by name alone when the entry has no ticket', () => {
    const out = agentStatuses([participant('a', 'Explorer', null)], [entry(1, { kind: 'agent_failed', speaker: 'Explorer', ticket: null })], state)
    expect(out.get('a')).toBe('failed')
  })
})
