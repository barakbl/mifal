import { afterEach, describe, expect, it, vi } from 'vitest'

afterEach(() => {
  vi.unstubAllGlobals()
  vi.resetModules()
})

const node = () => ({ connect: vi.fn(), start: vi.fn(), stop: vi.fn(), frequency: { value: 0, setValueAtTime: vi.fn(), linearRampToValueAtTime: vi.fn() }, gain: { value: 0, setValueAtTime: vi.fn(), linearRampToValueAtTime: vi.fn(), exponentialRampToValueAtTime: vi.fn() }, Q: { value: 0 }, buffer: null as unknown })

describe('playShred', () => {
  it('does nothing, and does not throw, without an AudioContext', async () => {
    vi.stubGlobal('AudioContext', undefined)
    const { playShred } = await import('./sound')
    expect(() => playShred()).not.toThrow()
  })

  it('does not throw when the audio API fails', async () => {
    vi.stubGlobal('AudioContext', class { constructor() { throw new Error('blocked') } })
    const { playShred } = await import('./sound')
    expect(() => playShred()).not.toThrow()
  })

  it('plays a noise burst through the context', async () => {
    const source = node()
    class Fake {
      state = 'running'
      currentTime = 0
      sampleRate = 8000
      destination = {}
      createBuffer(_c: number, n: number) { return { getChannelData: () => new Float32Array(n) } }
      createBufferSource() { return source }
      createBiquadFilter() { return node() }
      createGain() { return node() }
      createOscillator() { return node() }
    }
    vi.stubGlobal('AudioContext', Fake)
    const { playShred } = await import('./sound')
    playShred()
    expect(source.start).toHaveBeenCalledTimes(1)
    expect(source.stop).toHaveBeenCalledTimes(1)
  })
})
