import { describe, expect, it } from 'vitest'
import { mapNote } from '../testData'
import { BIG_REPO } from './layoutWhole'
import { MAX_R, layoutOverview } from './overview'
import { healthLines } from './Bubble'
import { levelLabel } from './style'

const note = (repo: string, type: string, i: number, over: Partial<Parameters<typeof mapNote>[0]> = {}) =>
  mapNote({ id: repo === 'topics' ? `topics/t${i}` : `repos/${repo}/${type}s/n${String(i).padStart(3, '0')}`, cluster: type, title: `n${i}`, ...over })
const hub = (repo: string) => mapNote({ id: `repos/${repo}/_hub`, cluster: 'hub', is_hub: true, title: 'hub' })
const many = (repo: string, count: number, types = ['gotcha', 'convention', 'decision', 'how-to-run', 'topic']) =>
  Array.from({ length: count }, (_, i) => note(repo, types[i % types.length], i))
const link = (src: string, dst: string, broken = false) => ({ src, dst, broken })

describe('layoutOverview', () => {
  it('puts the hub in the middle and one circle per non-empty type around it', () => {
    const notes = [hub('acme/app'), ...many('acme/app', 10, ['gotcha', 'decision'])]
    const o = layoutOverview(notes, [], { whole: false, repo: 'acme/app' })
    const mid = o.circles.find((c) => c.middle)!
    expect(mid).toMatchObject({ kind: 'hub', x: 0, y: 0, count: 10 })
    expect(o.circles.filter((c) => !c.middle).map((c) => c.cluster)).toEqual(['gotcha', 'decision'])
    for (const c of o.circles.filter((x) => !x.middle)) expect(Math.hypot(c.x, c.y)).toBeGreaterThan(mid.r + c.r)
  })

  it('counts the health of each type and leaves the hub out of the counts', () => {
    const notes = [hub('a/b'), note('a/b', 'gotcha', 1, { health: ['stale', 'broken'] }), note('a/b', 'gotcha', 2, { health: ['stale'] }), note('a/b', 'gotcha', 3, { health: ['never'] }), note('a/b', 'convention', 4)]
    const o = layoutOverview(notes, [], { whole: false, repo: 'a/b' })
    const g = o.circles.find((c) => c.cluster === 'gotcha')!
    expect(g).toMatchObject({ count: 3, stale: 2, broken: 1, never: 1, pending: 0 })
    expect(healthLines(g).map((l) => l.text)).toEqual(['2 stale', '1 broken', '1 unopened'])
    expect(healthLines(o.circles.find((c) => c.cluster === 'convention')!)).toEqual([])
  })

  it('adds the links between two types and skips broken links and links inside one type', () => {
    const g1 = note('a/b', 'gotcha', 1)
    const g2 = note('a/b', 'gotcha', 2)
    const d1 = note('a/b', 'decision', 3)
    const h = hub('a/b')
    const links = [link(g1.id, d1.id), link(d1.id, g2.id), link(g1.id, g2.id), link(g1.id, '?nowhere', true), link(g1.id, d1.id, true), link(h.id, g1.id)]
    const o = layoutOverview([h, g1, g2, d1], links, { whole: false, repo: 'a/b' })
    expect(o.edges.map((e) => [e.a, e.b, e.count].join(':')).sort()).toEqual(['decision:gotcha:2', 'gotcha:hub:1'].sort().map((x) => x))
  })

  it('stays at a handful of circles for a repo with 300 notes', () => {
    const o = layoutOverview([hub('a/b'), ...many('a/b', 300)], [], { whole: false, repo: 'a/b' })
    expect(o.circles).toHaveLength(6)
    expect(Math.max(...o.circles.map((c) => c.r))).toBeLessThanOrEqual(MAX_R)
  })

  it('whole brain: the shared topics in the middle, one circle per repo, "N clusters" for a big repo', () => {
    const notes = [...many('acme/a', BIG_REPO + 20), ...many('acme/b', 5, ['gotcha']), ...many('topics', 3, ['topic'])]
    const o = layoutOverview(notes, [link(notes[0].id, 'topics/t0')], { whole: true })
    const mid = o.circles.find((c) => c.middle)!
    expect(mid).toMatchObject({ label: 'Shared topics', x: 0, y: 0, count: 3 })
    expect(o.circles.filter((c) => !c.middle).map((c) => c.label)).toEqual(['acme/a', 'acme/b'])
    expect(o.circles.find((c) => c.label === 'acme/a')!.clusters).toBe(5)
    expect(o.circles.find((c) => c.label === 'acme/b')!.clusters).toBeUndefined()
    expect(o.edges).toEqual([{ id: 'repo:Shared topics|repo:acme/a', a: 'repo:Shared topics', b: 'repo:acme/a', count: 1 }])
  })

  it('whole brain without shared topics centres a lone repo', () => {
    const o = layoutOverview(many('acme/a', 4), [], { whole: true })
    expect(o.circles).toHaveLength(1)
    expect(o.circles[0]).toMatchObject({ x: 0, y: 0 })
  })
})

describe('levelLabel', () => {
  it('reads "Clusters" when zoomed out and a percentage when zoomed in', () => {
    expect(levelLabel('clusters', 0.4)).toBe('Clusters')
    expect(levelLabel('notes', 1.13)).toBe('113%')
    expect(levelLabel('notes', 0.5)).toBe('50%')
  })
})
