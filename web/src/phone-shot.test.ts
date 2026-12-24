import { describe, expect, it } from 'vitest'
import { pickShot, CLIP_HEIGHT, type ShotOptions, type ShotPage } from '../e2e/phone-shot'

function fake(sizes: Record<string, number>, height = 1000, dpr = 3) {
  const calls: ShotOptions[] = []
  const page: ShotPage = {
    async screenshot(o) {
      calls.push(o)
      const key = o.clip ? 'clip' : o.type
      return Buffer.alloc(sizes[key] ?? 1)
    },
    async evaluate<T>() { return { width: 360, height, dpr } as T },
  }
  return { page, calls }
}

describe('pickShot', () => {
  it('keeps a small PNG', async () => {
    const { page, calls } = fake({ png: 100 })
    expect((await pickShot(page, 1000)).ext).toBe('png')
    expect(calls).toHaveLength(1)
  })
  it('falls back to a JPEG when the PNG is too big', async () => {
    const { page, calls } = fake({ png: 5000, jpeg: 500 })
    const r = await pickShot(page, 1000)
    expect(r.ext).toBe('jpg')
    expect(calls[1]).toMatchObject({ type: 'jpeg', quality: 60 })
  })
  it('clips a very long page when the JPEG is still too big', async () => {
    const { page, calls } = fake({ png: 5000, jpeg: 4000, clip: 300 }, 9000)
    const r = await pickShot(page, 1000)
    expect(r.data.length).toBe(300)
    expect(calls[2].clip).toEqual({ x: 0, y: 0, width: 360, height: CLIP_HEIGHT })
  })
  it('keeps the JPEG of a short page that is still big (nothing to clip)', async () => {
    const { page } = fake({ png: 5000, jpeg: 4000 }, 2000)
    expect((await pickShot(page, 1000)).data.length).toBe(4000)
  })
  it('takes a page too tall for the device scale at CSS scale (WebKit on Linux refuses over 32767 px)', async () => {
    const { page, calls } = fake({ png: 100 }, 12000, 3)
    await pickShot(page, 1000)
    expect(calls[0].scale).toBe('css')
  })
  it('keeps the device scale for a page that fits', async () => {
    const { page, calls } = fake({ png: 100 }, 10000, 3)
    await pickShot(page, 1000)
    expect(calls[0].scale).toBeUndefined()
  })
  it('keeps CSS scale on the JPEG and the clip of a tall page', async () => {
    const { page, calls } = fake({ png: 5000, jpeg: 4000, clip: 300 }, 12000, 3)
    await pickShot(page, 1000)
    expect(calls.map((c) => c.scale)).toEqual(['css', 'css', 'css'])
  })
})
