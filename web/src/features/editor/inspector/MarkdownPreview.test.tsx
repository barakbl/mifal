import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { MarkdownPreview, parseBlocks, splitFrontmatter } from './MarkdownPreview'

describe('markdown preview', () => {
  it('splits frontmatter', () => {
    const r = splitFrontmatter('---\nname: Planner\nmodel: opus\n---\n# Hi')
    expect(r.meta).toEqual({ name: 'Planner', model: 'opus' })
    expect(r.body).toBe('# Hi')
  })
  it('parses blocks', () => {
    const b = parseBlocks('# T\n\ntext **bold**\n\n- a\n- b\n\n```\ncode\n```')
    expect(b.map((x) => x.t)).toEqual(['h', 'p', 'ul', 'code'])
  })
  it('renders without injecting html', () => {
    render(<MarkdownPreview source={'# Title\n\n<img src=x onerror=alert(1)> and `code`'} />)
    expect(screen.getByText('Title')).toBeInTheDocument()
    expect(document.querySelector('img')).toBeNull()
    expect(screen.getByText('code').tagName).toBe('CODE')
  })
})
