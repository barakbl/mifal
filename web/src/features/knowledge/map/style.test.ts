import { describe, expect, it } from 'vitest'
import { boxSize, clusterColor, lodOf, usageOf } from './style'

const n = (opened: number, cited: number, is_hub = false) => ({ opened, cited, is_hub })

describe('map style', () => {
  it('sizes a box by opened + cited, never smaller for more use', () => {
    const sizes = Array.from({ length: 40 }, (_, i) => boxSize(n(i, 0)))
    expect([...sizes].sort()).toEqual(sizes)
    expect(boxSize(n(0, 0))).toBe(1)
    expect(boxSize(n(3, 4))).toBe(2)
    expect(boxSize(n(20, 20))).toBe(3)
    expect(usageOf(n(2, 3))).toBe(5)
  })

  it('never makes the hub the smallest', () => {
    expect(boxSize(n(0, 0, true))).toBe(2)
  })

  it('gives each type its own colour token', () => {
    expect(clusterColor('gotcha')).toBe('var(--map-gotcha)')
  })

  it('steps the level of detail with the zoom', () => {
    expect([1, 0.6, 0.45, 0.3, 0.25, 0.2, 0.1].map(lodOf)).toEqual([0, 0, 1, 1, 2, 2, 3])
  })
})
