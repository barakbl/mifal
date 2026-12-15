import { describe, expect, it } from 'vitest'
import { refineNext, type RefineNextInput } from './refineNext'

const base: RefineNextInput = {
  applying: false, building: false, review: 'idle', jobFailed: false, budgetRanOut: false, demoDown: false, previous: 'v2', latest: 'v3', nextVersion: 'v4',
  work: 0, toDecide: 0, unverified: 0, checked: 0, pins: 0, autoReview: true, notNeeded: false, findings: 0,
}
const at = (over: Partial<RefineNextInput>) => refineNext({ ...base, ...over })

describe('the next action of the Refine step', () => {
  it('asks for a first change on an empty list and offers Inspect', () => {
    expect(at({})).toMatchObject({ title: 'Add your first change', action: 'inspect' })
  })

  it('says what Apply makes and whether review follows', () => {
    expect(at({ work: 4, pins: 4 })).toMatchObject({ title: 'Apply 4 changes', hint: 'Makes v4; review runs after.' })
    expect(at({ work: 1, pins: 1, autoReview: false })).toMatchObject({ title: 'Apply 1 change', hint: 'Makes v4; review is off.' })
  })

  it('tells to keep working while a job or a review runs', () => {
    expect(at({ applying: true, building: true, work: 2 }).title).toBe('Keep working while v4 is made')
    expect(at({ review: 'running' }).title).toBe('Keep working while v3 is reviewed')
  })

  it('puts the errors first: the budget, a failed job, a demo that does not load', () => {
    expect(at({ budgetRanOut: true, jobFailed: true, work: 3 }).title).toBe('Raise the budget, then Apply again')
    expect(at({ jobFailed: true, work: 3 }).title).toBe('Retry the job, or change what failed')
    expect(at({ demoDown: true })).toMatchObject({ title: 'Get the demo back', hint: 'Restore v2, or ask the designer to fix v3. Your changes are safe.' })
  })

  it('names the changes the self-check could not verify', () => {
    expect(at({ unverified: 1, pins: 4, checked: 3 }).title).toBe('Look at 1 change that was not verified')
  })

  it('points to Approve when the applied changes passed or the review needs no other round', () => {
    expect(at({ pins: 4, checked: 4 })).toMatchObject({ title: 'Approve the screens of v3', hint: 'All 4 changes passed their self-check.', action: 'approve' })
    expect(at({ pins: 1, notNeeded: true }).action).toBe('approve')
  })

  it('asks to decide findings before changes still to decide', () => {
    expect(at({ pins: 3, findings: 3, toDecide: 3 }).title).toBe('Decide 3 findings of the review')
    expect(at({ pins: 2, toDecide: 2 }).title).toBe('Decide 2 changes')
  })
})
