import { describe, expect, it } from 'vitest'
import { canSkip, hasContent, NO_CHANGE_CHOICES, noChangeLabel, notDoneLabel, overlapLabel, reviewBadgeText, ticketChangedLabel } from './lib'


describe('ticket changed review', () => {
  it('needs one of the choices before it can be sent', () => {
    expect(hasContent('ticket_changed', { answers: [''], note: 'a note' })).toBe(false)
    expect(hasContent('ticket_changed', { answers: ['continue'], note: '' })).toBe(true)
    expect(reviewBadgeText('ticket_changed', 0)).toBe('Ticket changed')
    expect(ticketChangedLabel('replan')).toBe('Re-plan')
    expect(ticketChangedLabel('x')).toBeNull()
  })
})

describe('overlap review', () => {
  it('needs one of the choices before it can be sent', () => {
    expect(hasContent('overlap', { answers: [''], note: 'a note' })).toBe(false)
    expect(hasContent('overlap', { answers: ['wait'], note: '' })).toBe(true)
    expect(reviewBadgeText('overlap', 0)).toBe('Overlap')
    expect(overlapLabel('drop')).toBe('Drop it')
    expect(overlapLabel('go')).toBe('Go ahead')
    expect(overlapLabel('x')).toBeNull()
  })
})

describe('not done review', () => {
  it('needs one of the choices before it can be sent', () => {
    expect(hasContent('not_done', { answers: [''], note: 'a note' })).toBe(false)
    expect(hasContent('not_done', { answers: ['backlog'], note: '' })).toBe(true)
    expect(reviewBadgeText('not_done', 0)).toBe('Not done?')
    expect(notDoneLabel('wontfix')).toBe("Close as won't fix")
    expect(notDoneLabel('x')).toBeNull()
  })
})

describe('nothing changed review (#1243)', () => {
  it('needs one of the four choices before it can be sent', () => {
    expect(hasContent('no_change', { answers: [''], note: 'a note' })).toBe(false)
    expect(hasContent('no_change', { answers: ['stop'], note: '' })).toBe(true)
    expect(reviewBadgeText('no_change', 0)).toBe('Nothing changed?')
    expect(NO_CHANGE_CHOICES.map((c) => c.value)).toEqual(['accept', 'again', 'ticket_changed', 'stop'])
    expect(noChangeLabel('accept')).toBe('Accept these findings')
    expect(noChangeLabel('x')).toBeNull()
  })
})

describe('ticket questions review', () => {
  const tq = [{ id: 'tq1' }, { id: 'tq2' }]
  it('can be sent empty: an empty answer skips', () => {
    expect(canSkip('questions', tq)).toBe(true)
    expect(hasContent('questions', { answers: ['', ''], note: '' }, tq)).toBe(true)
  })
  it('still needs content when the Planner asked too', () => {
    expect(canSkip('questions', [...tq, { id: 'q1' }])).toBe(false)
    expect(hasContent('questions', { answers: ['', '', ''], note: '' }, [...tq, { id: 'q1' }])).toBe(false)
    expect(hasContent('questions', { answers: [''], note: '' })).toBe(false)
  })
})
