import { describe, expect, it } from 'vitest'
import { makeIdea } from './fixtures'
import { activeGroup, filterIdeas, groupIdeas, haystack, matchText, neighbourMaturity, noteColor, NOTE_HUES, NO_FILTERS, sourceInfo, splitMarks, tagCounts, tilt, type NoteColor } from './lib'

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
  it('counts closed ideas in the total, the search and the tags', () => {
    expect(filterIdeas(all, NO_FILTERS).map((i) => i.id)).toEqual([1, 2, 3])
    expect(filterIdeas(all, { ...NO_FILTERS, tags: ['ui'] }).map((i) => i.id)).toEqual([1, 3])
    expect(filterIdeas(all, { ...NO_FILTERS, q: 'old' }).map((i) => i.id)).toEqual([3])
  })
  it('by tag (all tags), status and text together', () => {
    expect(filterIdeas(all, { ...NO_FILTERS, tags: ['infra', 'bug'] }).map((i) => i.id)).toEqual([2])
    expect(filterIdeas(all, { ...NO_FILTERS, status: 'parked' }).map((i) => i.id)).toEqual([2])
    expect(filterIdeas(all, { ...NO_FILTERS, q: 'backup', tags: ['ui'] })).toEqual([])
  })
})

describe('grouping', () => {
  it('by maturity always has the five columns, Closed too', () => {
    const g = groupIdeas(all, 'maturity')
    expect(g.map((x) => [x.id, x.ideas.length])).toEqual([['spark', 1], ['shaping', 1], ['ready', 0], ['in_work', 0], ['closed', 1]])
  })
  it('by status has Closed, and a closed idea is only there', () => {
    const g = groupIdeas(all, 'status')
    expect(g.map((x) => [x.id, x.ideas.length])).toEqual([['active', 1], ['needs_you', 0], ['parked', 1], ['closed', 1]])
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

describe('note colors', () => {
  it('come from the first tag, yellow otherwise', () => {
    const cases: [string[], NoteColor][] = [
      [['feature'], 'yellow'], [['ui', 'feature'], 'pink'], [['architecture'], 'blue'], [['research'], 'green'],
      [['bug', 'infra'], 'orange'], [['infra'], 'violet'], [['app'], 'teal'], [['mine'], 'yellow'], [[], 'yellow'],
    ]
    for (const [tags, color] of cases) expect(noteColor(tags)).toBe(color)
  })
  it('lean a little, always the same way', () => {
    for (let id = 1; id < 30; id++) {
      expect(tilt(id)).toBe(tilt(id))
      expect(Math.abs(tilt(id))).toBeGreaterThan(0)
      expect(Math.abs(tilt(id))).toBeLessThanOrEqual(1.6)
    }
  })
})

/** WCAG contrast of the note text on the note tint, as the CSS builds it (`color-mix(hue mix%, background)`, text 82% of foreground). */
describe('note contrast (4.5:1, light and dark)', () => {
  type RGB = [number, number, number]
  const hex = (h: string): RGB => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16)) as RGB
  const mix = (a: RGB, b: RGB, pctA: number): RGB => a.map((v, i) => (v * pctA + b[i] * (100 - pctA)) / 100) as RGB
  const lum = (c: RGB) => {
    const [r, g, b] = c.map((v) => { const s = v / 255; return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4 })
    return 0.2126 * r + 0.7152 * g + 0.0722 * b
  }
  const ratio = (a: RGB, b: RGB) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05) }
  const themes = { light: { bg: hex('#fbfbfc'), fg: hex('#0e0f12'), mix: 30 }, dark: { bg: hex('#0d0e10'), fg: hex('#f3f4f6'), mix: 22 } }
  for (const [name, th] of Object.entries(themes)) {
    for (const [color, hue] of Object.entries(NOTE_HUES)) {
      it(`${color} in ${name}`, () => {
        const tint = mix(hex(hue), th.bg, th.mix)
        const lightest = mix(tint, hex('#ffffff'), 84) // the top of the paper gradient is a little lighter
        const ink = mix(th.fg, tint, 82)
        expect(ratio(th.fg, tint)).toBeGreaterThanOrEqual(4.5)
        expect(ratio(ink, tint)).toBeGreaterThanOrEqual(4.5)
        if (name === 'light') expect(ratio(ink, lightest)).toBeGreaterThanOrEqual(4.5)
      })
    }
  }
})

describe('splitMarks and neighbours', () => {
  it('marks every searched word, ignoring case', () => {
    expect(splitMarks('Dark mode for emails', 'MODE dark')).toEqual([
      { text: 'Dark', mark: true }, { text: ' ', mark: false }, { text: 'mode', mark: true }, { text: ' for emails', mark: false },
    ])
    expect(splitMarks('a (b) c', '(b)')).toEqual([{ text: 'a ', mark: false }, { text: '(b)', mark: true }, { text: ' c', mark: false }])
    expect(splitMarks('plain', '')).toEqual([{ text: 'plain', mark: false }])
  })
  it('the column to the left or right, none at the ends', () => {
    expect(neighbourMaturity('spark', -1)).toBeNull()
    expect(neighbourMaturity('spark', 1)).toBe('shaping')
    expect(neighbourMaturity('closed', 1)).toBeNull()
    expect(neighbourMaturity('in_work', 1)).toBe('closed')
  })
})
