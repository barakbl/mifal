import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { ReviewBadge } from './ReviewBadge'

describe('the review badge', () => {
  it('says reviewed, changed since the last review, or clean, ', () => {
    const { rerender } = render(<ReviewBadge review="reviewed" />)
    expect(screen.getByTestId('review-badge')).toHaveTextContent('Reviewed')
    rerender(<ReviewBadge review="changed" />)
    expect(screen.getByTestId('review-badge')).toHaveTextContent('Changed since review')
    rerender(<ReviewBadge review="clean" />)
    expect(screen.getByTestId('review-badge')).toHaveTextContent('Clean')
  })

  it('shows nothing for a screen no review covered', () => {
    render(<ReviewBadge review={null} />)
    expect(screen.queryByTestId('review-badge')).toBeNull()
  })
})
