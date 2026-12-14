import { describe, expect, it } from 'vitest'
import { HttpError } from './client'
import { createdNotPlacedOf } from './created-not-placed'

describe('createdNotPlacedOf', () => {
  it('keeps only the reason of the server detail, for the alert that has its own headline', () => {
    const detail = 'Created issue #9, but could not assign it to the board: GitHub said no.'
    const e = new HttpError(409, detail, { reason: 'created_not_placed', number: 9, detail })
    const placed = createdNotPlacedOf(e)
    expect(placed?.message).toBe(detail)
    expect(placed?.reason).toBe('GitHub said no.')
  })
})
