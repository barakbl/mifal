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

describe('RangeChart where lower is better (#1460)', () => {
  const MINUTES = { id: 'plan_minutes', name: 'Planning time', unit: 'minutes', direction: 'lower' } as const
  function drawMinutes(over: Parameters<typeof labResult>[1], minDifference: number | null = 0.5) {
    const { container } = render(<RangeChart result={labResult('clear', over)} minDifference={minDifference} selfCheck={false} measure={MINUTES} />)
    const part = (name: string) => container.querySelector<HTMLElement>(`[data-part="${name}"]`)!
    return { part, left: (name: string) => parseFloat(part(name).style.left), width: (name: string) => parseFloat(part(name).style.width), container }
  }

  it('keeps B better on the right: the axis runs from +5 to \u22125 and a B that is 1.5 minutes faster sits right of zero', () => {
    const c = drawMinutes({ mean_difference: -1.5, low: -2.1, high: -0.9 })
    expect(c.part('min').textContent).toBe('+5 minutes')
    expect(c.part('max').textContent).toBe(`${MINUS}5 minutes`)
    expect(c.left('dot')).toBeCloseTo(65, 5)
    expect(c.left('bar')).toBeCloseTo(59, 5)
    expect(c.width('bar')).toBeCloseTo(12, 5)
    expect(c.left('band')).toBeCloseTo(45, 5)
    expect(c.width('band')).toBeCloseTo(10, 5)
    expect(c.container.querySelector('figcaption')!.textContent).toBe(`B is 1.5 minutes lower on average, which is better. The real difference is most likely between ${MINUS}2.1 and ${MINUS}0.9 minutes.`)
  })

  it('puts a slower B left of zero, on the side of "A better"', () => {
    const c = drawMinutes({ mean_difference: 1.5, low: 0.9, high: 2.1 })
    expect(c.left('dot')).toBeCloseTo(35, 5)
    expect(c.container.querySelector('figcaption')!.textContent).toContain('which is worse')
  })

  it('stops a range beyond the scale at its end', () => {
    const c = drawMinutes({ mean_difference: -1.5, low: -30, high: -0.9 }, null)
    expect(c.part('min').textContent).toBe('+50 minutes')
    expect(c.container.querySelector('[data-part="band"]')).toBeNull()
  })
})
