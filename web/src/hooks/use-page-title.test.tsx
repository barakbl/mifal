import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { usePageTitle } from './use-page-title'

function Page({ parts }: { parts: (string | null)[] }) {
  usePageTitle(parts)
  return null
}

describe('usePageTitle', () => {
  it('joins the parts and appends mifal, skipping empty ones', () => {
    document.title = 'mifal'
    render(<Page parts={['Board', null, 'acme']} />)
    expect(document.title).toBe('Board · acme · mifal')
  })

  it('updates when the parts change and restores the previous title on unmount', () => {
    document.title = 'before'
    const { rerender, unmount } = render(<Page parts={['A']} />)
    expect(document.title).toBe('A · mifal')
    rerender(<Page parts={['B']} />)
    expect(document.title).toBe('B · mifal')
    unmount()
    expect(document.title).toBe('before')
  })
})
