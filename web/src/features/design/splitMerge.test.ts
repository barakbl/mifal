import { describe, expect, it } from 'vitest'
import type { SplitDraft } from '@/lib/api/types'
import { dropReference } from './FinishChecks'
import { mergeEdits } from './splitMerge'

const draft = (key: string, over: Partial<SplitDraft> = {}): SplitDraft => ({
  key, title: `Ticket ${key}`, body: `Body ${key}`, blocked_by: [], screens: [{ screen: `Screen ${key}`, state: '' }], workflow: 'default', start: false, flows: [], requirements: [], ...over,
})

describe('making the list again keeps the person\'s edits (#1416)', () => {
  const original = [draft('t1', { requirements: ['R1'] }), draft('t2', { requirements: ['R2'], flows: ['f1'] })]
  // the new list has other keys and another order
  const fresh = [draft('x2', { title: 'Ticket t2', requirements: ['R2'], flows: ['f1'], body: 'Fresh 2' }), draft('x1', { title: 'Ticket t1', requirements: ['R1'], body: 'Fresh 1', screens: [{ screen: 'Screen t1', state: '' }] })]

  it('changes nothing for a list nobody edited', () => {
    const m = mergeEdits(original, original, fresh)
    expect(m.tickets).toEqual(fresh)
    expect(m.notKept).toEqual([])
  })

  it('keeps titles, workflow, start and added tickets, matched by the old title', () => {
    const edited = [
      draft('t1', { title: 'My first', workflow: 'other', start: true, requirements: ['R1'] }),
      draft('t2', { requirements: ['R2'], flows: ['f1'] }),
      draft('t3', { title: 'Mine', body: 'my ticket', blocked_by: ['t1'], screens: [], requirements: [], flows: [] }),
    ]
    const m = mergeEdits(original, edited, fresh)
    const byKey = Object.fromEntries(m.tickets.map((t) => [t.key, t]))
    expect(byKey.x1).toMatchObject({ title: 'My first', workflow: 'other', start: true, body: 'Fresh 1' })
    expect(byKey.x2).toMatchObject({ title: 'Ticket t2', workflow: 'default', start: false })
    const added = m.tickets[m.tickets.length - 1]
    expect(added).toMatchObject({ title: 'Mine', body: 'my ticket', blocked_by: ['x1'], requirements: [], flows: [] })
    expect(m.notKept).toEqual([])
  })

  it('says what it could not keep: an edited body (to put back), a removed ticket, moved ownership, a changed order', () => {
    const edited = [
      draft('t1', { body: 'Body t1 and my words', requirements: [] }),
      draft('t2', { requirements: ['R2', 'R1'], flows: ['f1'], blocked_by: ['t1'] }),
    ]
    const m = mergeEdits(original, edited, fresh)
    const ids = m.notKept.map((n) => n.id)
    expect(ids).toEqual(expect.arrayContaining(['body-x1', 'moved', 'order']))
    expect(m.notKept.find((n) => n.id === 'body-x1')).toMatchObject({ ticket: 'x1', body: 'Body t1 and my words' })
    expect(m.notKept.find((n) => n.id === 'moved')?.text).toContain('R1')
    const removed = mergeEdits(original, [original[1]], fresh)
    expect(removed.notKept.map((n) => n.id)).toContain('removed-t1')
    expect(removed.notKept.find((n) => n.id === 'removed-t1')?.text).toContain('Ticket t1')
  })

  it('says so when the person only moved a ticket up or down (blocked_by unchanged)', () => {
    const m = mergeEdits(original, [original[1], original[0]], fresh)
    expect(m.notKept.map((n) => n.id)).toContain('order')
    expect(mergeEdits(original, original, fresh).notKept.map((n) => n.id)).not.toContain('order')
  })

  it('says so when the person gave an id that nobody owned (a "not a requirement" undone) to a ticket', () => {
    const base = [draft('t1', { requirements: ['R1'] }), draft('t2')]
    const m = mergeEdits(base, [draft('t1', { requirements: ['R1', 'R7'] }), draft('t2')], [draft('x1', { title: 'Ticket t1', requirements: ['R1'] }), draft('x2', { title: 'Ticket t2' })])
    expect(m.notKept.find((n) => n.id === 'moved')?.text).toContain('R7')
  })

  it('matches by the most shared screens when no title matches, and names a ticket the new list has nothing like', () => {
    const renamed = [draft('t1', { title: 'Renamed by the agent', screens: [{ screen: 'Screen t1', state: '' }] })]
    const m = mergeEdits(original, [draft('t1', { title: 'Mine', screens: [{ screen: 'Screen t1', state: '' }] }), original[1]], [renamed[0], draft('z', { title: 'Other', screens: [{ screen: 'Elsewhere', state: '' }] })])
    expect(m.tickets[0].title).toBe('Mine') // t1 found by its screen
    expect(m.notKept.map((n) => n.id)).toContain('gone-t2')
  })
})

describe('dropping a reference from a criterion', () => {
  it('takes one id out of the line and leaves the rest of it', () => {
    const body = '## Acceptance criteria\n\n- The Plan step shows [R32], [R33] and [R34]\n- Other [R33] line\n'
    expect(dropReference(body, 'The Plan step shows [R32], [R33] and [R34]', 'R33')).toBe('## Acceptance criteria\n\n- The Plan step shows [R32] and [R34]\n- Other [R33] line\n')
    expect(dropReference('- See [R5]\n', 'See [R5]', 'R5')).toBe('- See\n')
  })
})
