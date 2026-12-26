import { describe, expect, it } from 'vitest'
import { kindOf, needsOwner, parseQuestions, unansweredCount, withDesignerDecides } from './questions'

describe('withDesignerDecides', () => {
  const md = '# T\n\n## Open questions\n- Who may edit?\n- How long?\n'

  it('writes every open question under ## Answers as Designer decides, never as Coder decides', () => {
    const out = withDesignerDecides(md)
    expect(out).toContain('## Answers\n- Who may edit? → Designer decides\n- How long? → Designer decides\n')
    expect(out).not.toContain('Coder decides')
  })

  it('keeps answers that exist and adds to the end of the section', () => {
    const out = withDesignerDecides(`${md}\n## Answers\n- How long? → 10 s\n\n## Notes\n- x\n`)
    expect(parseQuestions(out).map((q) => q.answer)).toEqual(['Designer decides', '10 s'])
    expect(out.indexOf('Who may edit? → Designer decides')).toBeLessThan(out.indexOf('## Notes'))
  })

  it('leaves a brief with nothing open as it is', () => {
    expect(withDesignerDecides('# T\n')).toBe('# T\n')
  })

  it('with no screens the coder decides, and a dialog or window question stays open', () => {
    const out = withDesignerDecides(md, false, ['How long?'])
    expect(out).toContain('- Who may edit? → Coder decides')
    expect(out).not.toContain('How long? →')
    expect(parseQuestions(out).find((q) => q.question === 'How long?')?.kind).toBe('open')
  })
})

describe('the kind of an answer', () => {
  it.each([
    [null, 'open'], ['Designer decides', 'pending'], ['Designer decides: small', 'pending'],
    ['Designer decided: undo for a card.', 'designer'], ['Owner corrected: a dialog.', 'corrected'],
    ['Coder decides: x', 'coder'], ['Green', 'owner'],
  ])('%s is %s', (answer, kind) => expect(kindOf(answer)).toBe(kind))

  it('reads an answer that holds an arrow by its last one', () => {
    const q = parseQuestions('## Open questions\n- Q?\n\n## Answers\n- Q? → Owner corrected: a -> b\n')
    expect(q[0].kind).toBe('corrected')
  })
})

describe('what waits for the owner', () => {
  const surface = 'Delete: undo or a confirm dialog?'
  const md = `## Open questions\n- ${surface}\n- Colour?\n\n## Answers\n- ${surface} → Coder decides\n- Colour? → Designer decides\n`

  it('counts an old Coder decides on a dialog question, and the designer\'s gap only once something is built', () => {
    expect(needsOwner(md, [surface], false)).toBe(1)
    expect(needsOwner(md, [surface], true)).toBe(2)
    expect(needsOwner(md, [surface], false, false)).toBe(2)
    expect(needsOwner(md, [], false)).toBe(0)
    expect(unansweredCount(md)).toBe(1)
  })
})
