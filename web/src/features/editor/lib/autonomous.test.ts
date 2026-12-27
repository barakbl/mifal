import { describe, expect, it } from 'vitest'
import type { WorkflowNode } from '@/lib/api/types'
import { defaultPlace, hasPlace, placeOf } from './autonomous'

const agent = (file: string | null, extra: Partial<Extract<WorkflowNode, { type: 'agent' }>> = {}): WorkflowNode =>
  ({ id: 'n', type: 'agent', name: 'n', position: { x: 0, y: 0 }, agent: file, model: null, ...extra })
const check = (kind: string | null, extra: Partial<Extract<WorkflowNode, { type: 'check' }>> = {}): WorkflowNode =>
  ({ id: 'c', type: 'check', name: 'c', position: { x: 0, y: 0 }, check_id: null, check_kind: kind as never, ...extra })

// the same table as server/tests/test_autonomous_steps.py
describe('where a step runs in an autonomous umbrella (#1526)', () => {
  it.each([
    ['agent-reviewer.md', 'ticket'], ['agent-security.md', 'ticket'], ['agent-migration.md', 'ticket'],
    ['agent-ui.md', 'gate'], ['agent-ux.md', 'gate'], ['agent-ui-ux.md', 'gate'], ['agent-docs.md', 'gate'],
    ['agent-spec.md', 'gate'], ['agent-my-own-reviewer.md', 'ticket'], [null, 'ticket'],
  ])('reviewer %s runs %s by default', (file, place) => {
    expect(defaultPlace(agent(file))).toBe(place)
    expect(placeOf(agent(file), true)).toBe(place)
  })

  it.each([
    ['lint', 'ticket'], ['typecheck', 'ticket'], ['build', 'ticket'], ['test', 'ticket'], ['net', 'ticket'],
    ['net_first', 'ticket'], [null, 'ticket'], ['ci', 'gate'], ['contract', 'gate'],
  ])('check %s runs %s by default', (kind, place) => {
    expect(placeOf(check(kind), false)).toBe(place)
  })

  it('lets the setting of a step win both ways', () => {
    expect(placeOf(agent('agent-ui.md', { in_autonomous: 'ticket' }), true)).toBe('ticket')
    expect(placeOf(agent('agent-reviewer.md', { in_autonomous: 'gate' }), true)).toBe('gate')
    expect(placeOf(check('ci', { in_autonomous: 'ticket' }), false)).toBe('ticket')
    expect(placeOf(check('lint', { in_autonomous: null }), false)).toBe('ticket')
  })

  it('gives only reviewers and checks a place', () => {
    expect(hasPlace(agent('agent-coder.md'), false)).toBe(false)
    expect(placeOf(agent('agent-coder.md', { in_autonomous: 'gate' }), false)).toBe('ticket')
    expect(hasPlace(agent('agent-ui.md'), true)).toBe(true)
    expect(hasPlace(check('test'), false)).toBe(true)
  })
})
