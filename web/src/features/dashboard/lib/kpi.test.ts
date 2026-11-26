import { describe, expect, it } from 'vitest'
import { delta, deltaLabel, deltaPoints, formatPct, successBreakdown, tokenSplit } from './kpi'

describe('kpi delta', () => {
  it('cost going down is good, going up is bad', () => {
    expect(delta(5, 10, 'down')).toMatchObject({ dir: 'down', tone: 'good', text: '50%' })
    expect(delta(15, 10, 'down')).toMatchObject({ dir: 'up', tone: 'bad', text: '50%' })
  })
  it('success and merge rate going up is good', () => {
    expect(delta(12, 10, 'up')).toMatchObject({ dir: 'up', tone: 'good', text: '20%' })
    expect(deltaPoints(90, 80, 'up')).toMatchObject({ dir: 'up', tone: 'good', text: '10 pt' })
    expect(deltaPoints(70, 80, 'up')).toMatchObject({ dir: 'down', tone: 'bad' })
  })
  it('handles missing and zero previous values and tiny changes', () => {
    expect(delta(null, 3, 'up').dir).toBe('none')
    expect(delta(3, null, 'up').text).toBe('—')
    expect(delta(4, 0, 'up')).toMatchObject({ dir: 'new', tone: 'neutral', text: 'new' })
    expect(delta(0, 0, 'down').dir).toBe('flat')
    expect(delta(100.1, 100, 'up').dir).toBe('flat')
    expect(delta(1.234, 1, 'up').text).toBe('23%')
    expect(delta(1.05, 1, 'up').text).toBe('5.0%')
  })
  it('has a readable aria label with direction and verdict', () => {
    expect(deltaLabel(delta(5, 10, 'down'), 'Cost')).toBe('Cost: down 50% against the previous window, better')
    expect(deltaLabel(delta(null, null, 'up'), 'Runs')).toContain('no previous data')
  })
  it('formats', () => {
    expect(formatPct(87.6)).toBe('88%')
    expect(formatPct(null)).toBe('—')
    expect(successBreakdown({ succeeded: 8, failed: 2, cancelled: 1 })).toBe('✓ 8 succeeded · ✕ 2 failed · ⊘ 1 cancelled')
  })
  it('splits tokens into shares', () => {
    const s = tokenSplit({ input: 10, output: 10, cache_write: 20, cache_read: 60 })
    expect(s.map((x) => x.key)).toEqual(['input', 'output', 'cache_write', 'cache_read'])
    expect(s.map((x) => x.pct)).toEqual([10, 10, 20, 60])
    expect(tokenSplit({ input: 0, output: 0, cache_write: 0, cache_read: 0 }).every((x) => x.pct === 0)).toBe(true)
  })
})
