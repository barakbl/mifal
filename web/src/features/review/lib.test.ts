import { describe, expect, it } from 'vitest'
import { hasContent, reviewBadgeText, ticketChangedLabel } from './lib'


describe('ticket changed review', () => {
  it('needs one of the choices before it can be sent', () => {
    expect(hasContent('ticket_changed', { answers: [''], note: 'a note' })).toBe(false)
    expect(hasContent('ticket_changed', { answers: ['continue'], note: '' })).toBe(true)
    expect(reviewBadgeText('ticket_changed', 0)).toBe('Ticket changed')
    expect(ticketChangedLabel('replan')).toBe('Re-plan')
    expect(ticketChangedLabel('x')).toBeNull()
  })
})
