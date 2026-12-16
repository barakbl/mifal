import { describe, expect, it } from 'vitest'
import { checklistItems, deriveSteps, nextAction, shownStep, type StudioInput } from './studioSteps'

const base: StudioInput = {
  briefApproved: false, openQuestions: 0, planned: false, built: 0, hasOption: false, busy: false,
  screensDone: 0, screensTotal: 0, noShot: 0, openChanges: 0,
}
const ready: StudioInput = { ...base, briefApproved: true, planned: true, built: 1, hasOption: true, screensDone: 3, screensTotal: 3 }
const state = (i: StudioInput) => Object.fromEntries(deriveSteps(i).map((s) => [s.id, s.state]))

describe('deriveSteps', () => {
  it('starts on the brief, the rest not started', () => {
    expect(state(base)).toEqual({ brief: 'current', options: 'not-started', build: 'not-started', refine: 'not-started', approve: 'not-started', finish: 'not-started' })
  })
  it('moves on as each step is complete', () => {
    expect(state({ ...base, briefApproved: true }).options).toBe('current')
    expect(state({ ...base, briefApproved: true, planned: true })).toMatchObject({ brief: 'done', options: 'done', build: 'current' })
    expect(state({ ...base, briefApproved: true, planned: true, built: 1, hasOption: true, screensTotal: 2, screensDone: 1 })).toMatchObject({ build: 'done', refine: 'done', approve: 'current' })
  })
  it('lands on Finish when everything is done', () => {
    expect(state(ready)).toMatchObject({ approve: 'done', finish: 'current' })
  })
  it('a done step keeps its missing count', () => {
    const steps = deriveSteps({ ...ready, openQuestions: 2, screensDone: 1 })
    expect(steps.find((s) => s.id === 'brief')).toMatchObject({ state: 'done', missing: 2 })
    expect(steps.find((s) => s.id === 'approve')).toMatchObject({ state: 'current', missing: 2 })
  })
  it('open changes or a running job keep Refine current', () => {
    expect(state({ ...ready, openChanges: 1 }).refine).toBe('current')
    expect(state({ ...ready, busy: true }).build).toBe('current')
  })
  it('an Apply job keeps Refine current and open: only a build job takes the Build step back', () => {
    const apply = state({ ...ready, busy: true, building: false })
    expect(apply.build).toBe('done')
    expect(apply.refine).toBe('current')
    expect(state({ ...ready, busy: true, building: true }).build).toBe('current')
  })
  it('a not started step says what unlocks it, Finish is never locked', () => {
    const steps = deriveSteps(base)
    expect(steps.find((s) => s.id === 'build')?.locked).toBe('Plan the options first.')
    expect(steps.find((s) => s.id === 'options')?.locked).toBeNull()
    expect(steps.find((s) => s.id === 'brief')?.locked).toBeNull()
    expect(steps.find((s) => s.id === 'finish')?.locked).toBeNull()
  })
})

describe('shownStep', () => {
  it('opens a done step on request, not a locked one', () => {
    const steps = deriveSteps({ ...base, briefApproved: true, planned: true })
    expect(shownStep(steps, 'brief')).toBe('brief')
    expect(shownStep(steps, 'approve')).toBe('build')
    expect(shownStep(steps, 'finish')).toBe('finish')
    expect(shownStep(steps, 'nonsense')).toBe('build')
    expect(shownStep(steps, null)).toBe('build')
  })
})

describe('nextAction', () => {
  const next = (i: StudioInput) => nextAction(deriveSteps(i), i)
  it('names the one thing the current step asks for', () => {
    expect(next(base)).toMatchObject({ step: 'brief', title: 'Approve the brief' })
    expect(next({ ...ready, screensDone: 1 })).toMatchObject({ step: 'approve', title: 'Approve 2 screens' })
    expect(next({ ...ready, openChanges: 1 })).toMatchObject({ step: 'refine', title: 'Decide 1 open change' })
    expect(next(ready)).toMatchObject({ step: 'finish' })
  })
})

describe('checklistItems', () => {
  it('all done', () => {
    expect(checklistItems(ready).every((i) => i.done)).toBe(true)
  })
  it('some missing, each item says where it is fixed', () => {
    const items = checklistItems({ ...ready, briefApproved: false, openQuestions: 1, screensDone: 1, noShot: 2, openChanges: 3 })
    expect(items.filter((i) => !i.done).map((i) => [i.id, i.count, i.step])).toEqual([
      ['brief', 1, 'brief'], ['questions', 1, 'brief'], ['screens', 2, 'approve'], ['shots', 2, 'refine'], ['changes', 3, 'refine'],
    ])
    expect(items.find((i) => i.id === 'screens')?.label).toBe('Screens approved 1/3')
  })
  it('with no screens yet, screens and screenshots are pending, not 0/0 or done', () => {
    for (const hasOption of [false, true]) {
      const items = checklistItems({ ...ready, hasOption, screensDone: 0, screensTotal: 0 })
      const rows = items.filter((i) => i.id === 'screens' || i.id === 'shots')
      expect(rows.every((i) => !i.done && i.pending && !i.label.includes('0/0'))).toBe(true)
      expect(rows[0].label).toBe(hasOption ? 'Screens: building' : 'Screens: after you pick an option')
    }
  })
})
