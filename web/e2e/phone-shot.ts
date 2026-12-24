// A phone-audit screenshot that an agent can open (docs/phone-audit.md, "Image size"): a PNG when it is at most
// PHONE_AUDIT_MAX_KB (600), else a JPEG (q60), else a JPEG of the top 4000 px (q40). Never a failure of the audit.
import fs from 'node:fs'
import path from 'node:path'

export const MAX_BYTES = Number(process.env.PHONE_AUDIT_MAX_KB ?? 600) * 1024
export const CLIP_HEIGHT = 4000

export const MAX_PIXELS = 32767 // WebKit on Linux refuses a screenshot larger than this on any side

export interface ShotOptions { type: 'png' | 'jpeg'; quality?: number; fullPage: true; scale?: 'css'; clip?: { x: number; y: number; width: number; height: number } }
export interface ShotPage {
  screenshot(opts: ShotOptions): Promise<Buffer>
  evaluate<T>(fn: () => T): Promise<T>
}

/** The bytes and extension to save: the first of PNG, JPEG q60, clipped JPEG q40 that fits `maxBytes` (the last is kept regardless). */
export async function pickShot(page: ShotPage, maxBytes = MAX_BYTES): Promise<{ ext: 'png' | 'jpg'; data: Buffer }> {
  // A page taller than MAX_PIXELS at the device scale (about 10,900 CSS px at 3x) is shot at CSS scale: decided by size, not platform.
  const dims = await page.evaluate(() => ({ width: document.documentElement.clientWidth, height: document.documentElement.scrollHeight, dpr: window.devicePixelRatio || 1 }))
  const scale: { scale?: 'css' } = dims.height * dims.dpr > MAX_PIXELS || dims.width * dims.dpr > MAX_PIXELS ? { scale: 'css' } : {}
  const png = await page.screenshot({ type: 'png', fullPage: true, ...scale })
  if (png.length <= maxBytes) return { ext: 'png', data: png }
  const jpg = await page.screenshot({ type: 'jpeg', quality: 60, fullPage: true, ...scale })
  if (jpg.length <= maxBytes) return { ext: 'jpg', data: jpg }
  const { width, height } = dims
  if (height <= CLIP_HEIGHT) return { ext: 'jpg', data: jpg }
  const clipped = await page.screenshot({ type: 'jpeg', quality: 40, fullPage: true, ...scale, clip: { x: 0, y: 0, width, height: CLIP_HEIGHT } })
  return { ext: 'jpg', data: clipped }
}

/** Writes `<stem>.png` or `<stem>.jpg`; returns the path relative to `base` (the report's `screenshot`). */
export async function saveShot(page: ShotPage, stem: string, base: string, maxBytes = MAX_BYTES): Promise<string> {
  const { ext, data } = await pickShot(page, maxBytes)
  const file = `${stem}.${ext}`
  fs.mkdirSync(path.dirname(file), { recursive: true })
  fs.writeFileSync(file, data)
  return path.relative(base, file)
}
