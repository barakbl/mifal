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

describe('MarkdownPreview tables and links', () => {
  it('renders a GFM table and clickable http(s) links, not other schemes', () => {
    const md = '| A | B |\n| --- | --- |\n| [x](https://e.com/a) | https://e.com/b |\n\n[bad](javascript:alert(1))'
    const { container } = render(<MarkdownPreview source={md} />)
    expect(container.querySelectorAll('th')).toHaveLength(2)
    const links = [...container.querySelectorAll('a')].map((a) => a.getAttribute('href'))
    expect(links).toEqual(['https://e.com/a', 'https://e.com/b'])
  })
})
