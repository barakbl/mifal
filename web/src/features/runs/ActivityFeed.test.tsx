import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { InlineCode } from './ActivityFeed'

describe('InlineCode', () => {
  it('renders `backticked` parts as code, without the backtick characters', () => {
    const { container } = render(<p><InlineCode text="Label `mifal:wf:second` added on GitHub: reverted" /></p>)
    expect(screen.getByText('mifal:wf:second').tagName).toBe('CODE')
    expect(container).toHaveTextContent('Label mifal:wf:second added on GitHub: reverted')
    expect(container.textContent).not.toContain('`')
  })
  it('leaves a message without backticks as it is', () => {
    const { container } = render(<p><InlineCode text="Run started" /></p>)
    expect(container.querySelector('code')).toBeNull()
    expect(container).toHaveTextContent('Run started')
  })
})
