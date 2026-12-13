import { afterEach, describe, expect, it, vi } from 'vitest'
import { undoDuration } from './undo-toast'

function mockMedia(matching: string[]) {
  vi.stubGlobal('matchMedia', (q: string) => ({ matches: matching.includes(q), addEventListener() {}, removeEventListener() {} }))
}

describe('undoDuration', () => {
  afterEach(() => vi.unstubAllGlobals())
  it('is at least 8 s on a coarse pointer', () => {
    mockMedia(['(pointer: coarse)'])
    expect(undoDuration()).toBeGreaterThanOrEqual(8000)
  })
  it('is at least 8 s on a phone width', () => {
    mockMedia(['(max-width: 767px)'])
    expect(undoDuration()).toBeGreaterThanOrEqual(8000)
  })
  it('is shorter on a desktop', () => {
    mockMedia([])
    expect(undoDuration()).toBeLessThan(8000)
  })
})
