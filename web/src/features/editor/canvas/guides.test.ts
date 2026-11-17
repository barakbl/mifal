import { describe, expect, it } from 'vitest'
import { computeGuides } from './guides'

describe('computeGuides', () => {
  it('draws a vertical guide when left edges align', () => {
    const g = computeGuides([{ x: 100, y: 300, width: 224, height: 80 }], [{ x: 100, y: 0, width: 224, height: 80 }])
    expect(g.some((x) => x.axis === 'v' && x.pos === 100)).toBe(true)
    // center and right edges align too
    expect(g.filter((x) => x.axis === 'v')).toHaveLength(3)
  })
  it('draws a horizontal guide for aligned tops', () => {
    const g = computeGuides([{ x: 0, y: 48, width: 224, height: 80 }], [{ x: 500, y: 48, width: 100, height: 40 }])
    expect(g.some((x) => x.axis === 'h' && x.pos === 48)).toBe(true)
  })
  it('returns nothing when nothing aligns or inputs are empty', () => {
    expect(computeGuides([{ x: 3, y: 5, width: 10, height: 10 }], [{ x: 100, y: 100, width: 10, height: 10 }])).toEqual([])
    expect(computeGuides([], [])).toEqual([])
  })
})
