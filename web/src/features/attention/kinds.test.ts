import { describe, expect, it } from 'vitest'
import { describeKinds } from './kinds'

describe('describeKinds', () => {
  it('counts the kinds in the inbox order, singular and plural', () => {
    const kinds = ['needs_review', 'merge_failed', 'needs_review'] as const
    expect(describeKinds(kinds.map((kind) => ({ kind })))).toBe('1 merge failed · 2 need review')
    expect(describeKinds([{ kind: 'question' }, { kind: 'brain' }])).toBe('1 question · 1 brain change')
  })
  it('counts the manager\'s suggestions', () => {
    expect(describeKinds([{ kind: 'manager' }, { kind: 'manager' }])).toBe('2 suggestions')
  })
  it('is empty for nothing', () => {
    expect(describeKinds([])).toBe('')
  })
})
