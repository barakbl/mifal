import { describe, expect, it } from 'vitest'
import { parseQuestions, unansweredCount, withDesignerDecides } from './questions'

describe('withDesignerDecides', () => {
  const md = '# T\n\n## Open questions\n- Who may edit?\n- How long?\n'

  it('writes every open question under ## Answers as Coder decides', () => {
    const out = withDesignerDecides(md)
    expect(out).toContain('## Answers\n- Who may edit? → Coder decides\n- How long? → Coder decides\n')
    expect(unansweredCount(out)).toBe(0)
  })

  it('keeps answers that exist and adds to the end of the section', () => {
    const out = withDesignerDecides(`${md}\n## Answers\n- How long? → 10 s\n\n## Notes\n- x\n`)
    expect(parseQuestions(out).map((q) => q.answer)).toEqual(['Coder decides', '10 s'])
    expect(out.indexOf('Who may edit? → Coder decides')).toBeLessThan(out.indexOf('## Notes'))
  })

  it('leaves a brief with nothing open as it is', () => {
    expect(withDesignerDecides('# T\n')).toBe('# T\n')
  })
})
