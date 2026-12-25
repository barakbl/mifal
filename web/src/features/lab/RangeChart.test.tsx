import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { labResult } from './fixtures'
import { RangeChart } from './RangeChart'
import { spanFor } from './result'

const MINUS = '\u2212'

function draw(over: Parameters<typeof labResult>[1], minDifference: number | null = 0.05) {
  const { container } = render(<RangeChart result={labResult('clear', over)} minDifference={minDifference} selfCheck={false} />)
  const part = (name: string) => container.querySelector<HTMLElement>(`[data-part="${name}"]`)
  const num = (name: string, prop: 'left' | 'width') => parseFloat(part(name)!.style[prop])
  return { part, num, text: (name: string) => part(name)?.textContent }
}

describe('RangeChart scale', () => {
  it('fits experiment 1: -40 to +40, dot at 77.6 %, bar 56.2 % to 99 %', () => {
    const c = draw({ mean_difference: 0.221, low: 0.0495, high: 0.392 }, 0.1)
    expect(c.text('min')).toBe(`${MINUS}40`)
    expect(c.text('max')).toBe('+40')
    expect(c.text('zero-label')).toBe('0')
    expect(c.num('dot', 'left')).toBeCloseTo(77.6, 0)
    expect(Math.abs(c.num('dot', 'left') - 77.6)).toBeLessThan(0.5)
    expect(Math.abs(c.num('bar', 'left') - 56.2)).toBeLessThan(0.5)
    expect(Math.abs(c.num('bar', 'left') + c.num('bar', 'width') - 99)).toBeLessThan(0.5)
    expect(c.num('band', 'left')).toBeCloseTo(37.5, 5)
    expect(c.num('band', 'width')).toBeCloseTo(25, 5)
  })

  it('keeps 18 on each side for a small difference', () => {
    const c = draw({ mean_difference: 0.055, low: -0.01, high: 0.12 })
    expect(c.text('min')).toBe(`${MINUS}18`)
    expect(c.text('max')).toBe('+18')
    expect(c.num('dot', 'left')).toBeCloseTo(((5.5 + 18) / 36) * 100, 5)
  })

  it('fits a large negative difference', () => {
    const c = draw({ mean_difference: -0.3, low: -0.47, high: -0.13 })
    expect(c.text('min')).toBe(`${MINUS}50`)
    expect(c.text('max')).toBe('+50')
    expect(c.num('dot', 'left')).toBeLessThan(50)
    expect(c.num('bar', 'left') + c.num('bar', 'width')).toBeLessThan(50)
  })

  it('puts exactly 100 points at the end', () => {
    const c = draw({ mean_difference: 1, low: 0.5, high: 1 })
    expect(c.text('max')).toBe('+100')
    expect(c.num('dot', 'left')).toBeCloseTo(100, 5)
  })

  it('stops a range beyond 100 points at the end', () => {
    const c = draw({ mean_difference: 0.5, low: -2.66, high: 3.66 })
    expect(c.text('max')).toBe('+100')
    expect(c.num('bar', 'left')).toBeCloseTo(0, 5)
    expect(c.num('bar', 'width')).toBeCloseTo(100, 5)
  })

  it('does not round an exact 30 up to 40', () => {
    expect(spanFor([0.3])).toBe(30)
    expect(spanFor([0.1804])).toBe(20)
    expect(spanFor([0.18])).toBe(18)
  })

  it('works without a range', () => {
    const c = draw({ mean_difference: 0.221, low: undefined, high: undefined }, 0.1)
    expect(c.part('bar')).toBeNull()
    expect(c.text('max')).toBe('+30')
    expect(c.part('band')).not.toBeNull()
  })

  it('works without a smallest difference', () => {
    const c = draw({ mean_difference: 0.221, low: 0.0495, high: 0.392 }, null)
    expect(c.part('band')).toBeNull()
    expect(c.text('max')).toBe('+40')
  })
})
