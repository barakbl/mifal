import { describe, expect, it } from 'vitest'
import { makeIdea } from './fixtures'
import { activeGroup, filterIdeas, groupIdeas, haystack, matchText, NO_FILTERS, sourceInfo, tagCounts } from './lib'

const dark = makeIdea(1, { title: 'Dark mode', tags: ['ui'], maturity: 'shaping', brief: 'Themes brief' })
const backup = makeIdea(2, { title: 'Backup', tags: ['infra', 'bug'], status: 'parked' })
const old = makeIdea(3, { title: 'Old one', maturity: 'closed', tags: ['ui'] })
const all = [dark, backup, old]

describe('search', () => {
  it('needs every word, in the title, notes, brief or tags, ignoring case', () => {
    expect(matchText(haystack(dark), 'DARK themes')).toBe(true)
    expect(matchText(haystack(dark), 'ui')).toBe(true)
    expect(matchText(haystack(dark), 'dark purple')).toBe(false)
    expect(matchText(haystack(dark), '   ')).toBe(true)
  })

  it('searches the notes too', () => {
    const idea = makeIdea(9, { title: 'x', notes: [{ id: 1, text: 'a later thought about colours', via: 'page', created_at: '' }] })
    expect(filterIdeas([idea], { ...NO_FILTERS, q: 'colours' })).toEqual([idea])
  })
})

describe('filters', () => {
  it('hides closed ideas unless asked', () => {
    expect(filterIdeas(all, NO_FILTERS).map((i) => i.id)).toEqual([1, 2])
    expect(filterIdeas(all, { ...NO_FILTERS, showClosed: true }).map((i) => i.id)).toEqual([1, 2, 3])
  })
  it('by tag (all tags), status and text together', () => {
    expect(filterIdeas(all, { ...NO_FILTERS, tags: ['infra', 'bug'] }).map((i) => i.id)).toEqual([2])
    expect(filterIdeas(all, { ...NO_FILTERS, status: 'parked' }).map((i) => i.id)).toEqual([2])
    expect(filterIdeas(all, { ...NO_FILTERS, q: 'backup', tags: ['ui'] })).toEqual([])
  })
})

describe('grouping', () => {
  it('by maturity keeps the empty columns and adds Closed only when shown', () => {
    const g = groupIdeas([dark, backup], 'maturity')
    expect(g.map((x) => [x.id, x.ideas.length])).toEqual([['spark', 1], ['shaping', 1], ['ready', 0], ['in_work', 0]])
    expect(groupIdeas(all, 'maturity', true).at(-1)?.id).toBe('closed')
  })
  it('by status and by tag (an idea sits in every tag it has; untagged ones go last)', () => {
    expect(groupIdeas([dark, backup], 'status').find((g) => g.id === 'parked')?.ideas).toEqual([backup])
    const tags = groupIdeas([dark, backup, makeIdea(4)], 'tag')
    expect(tags.map((g) => g.id)).toEqual(['bug', 'infra', 'ui', ''])
    expect(tags.find((g) => g.id === 'ui')?.ideas).toEqual([dark])
  })
})

describe('activeGroup (the phone tab)', () => {
  it('keeps the picked tab while it has ideas', () => {
    expect(activeGroup(groupIdeas([dark, backup], 'maturity'), 'shaping')).toBe('shaping')
  })
  it('falls back to the first group with ideas, never an empty Spark tab', () => {
    const groups = groupIdeas([dark], 'maturity') // Spark is empty, Shaping has the match
    expect(activeGroup(groups, null)).toBe('shaping')
    expect(activeGroup(groups, 'spark')).toBe('shaping')
    expect(activeGroup(groups, 'ready')).toBe('shaping')
  })
  it('with nothing anywhere it stays on the picked or first group', () => {
    expect(activeGroup(groupIdeas([], 'maturity'), null)).toBe('spark')
    expect(activeGroup([], null)).toBe('')
  })
})

describe('tagCounts', () => {
  it('lists the starter set first, then used tags, with counts', () => {
    const out = tagCounts([dark, makeIdea(5, { tags: ['mine'] })], ['ui', 'bug'])
    expect(out).toEqual([{ tag: 'ui', count: 1 }, { tag: 'bug', count: 0 }, { tag: 'mine', count: 1 }])
  })
})

describe('sourceInfo', () => {
  it('names the channel, keeps the detail and explains each kind', () => {
    expect(sourceInfo({ source_kind: 'telegram', source_detail: 'voice note' })).toEqual({
      where: 'Telegram', detail: 'voice note', explain: 'Sent from your Telegram bot. The text is kept as written.', runNumber: null,
    })
    expect(sourceInfo({ source_kind: 'claude', source_detail: '' }).explain).toContain('Claude Code session')
    expect(sourceInfo({ source_kind: 'page', source_detail: '' }).where).toBe('the Ideas page')
    expect(sourceInfo({ source_kind: 'run', source_detail: 'run #118, step Tests' })).toMatchObject({ where: 'A run', runNumber: 118 })
    expect(sourceInfo({ source_kind: 'run', source_detail: 'chat' }).runNumber).toBeNull()
  })
})
