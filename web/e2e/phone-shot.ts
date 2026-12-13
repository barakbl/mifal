// A phone-audit screenshot that an agent can open (docs/phone-audit.md, "Image size"): a PNG when it is at most
// PHONE_AUDIT_MAX_KB (600), else a JPEG (q60), else a JPEG of the top 4000 px (q40). Never a failure of the audit.
import fs from 'node:fs'
import path from 'node:path'

export const MAX_BYTES = Number(process.env.PHONE_AUDIT_MAX_KB ?? 600) * 1024
export const CLIP_HEIGHT = 4000

export interface ShotOptions { type: 'png' | 'jpeg'; quality?: number; fullPage: true; clip?: { x: number; y: number; width: number; height: number } }
export interface ShotPage {
  screenshot(opts: ShotOptions): Promise<Buffer>
  evaluate<T>(fn: () => T): Promise<T>
}

/** The bytes and extension to save: the first of PNG, JPEG q60, clipped JPEG q40 that fits `maxBytes` (the last is kept regardless). */
export async function pickShot(page: ShotPage, maxBytes = MAX_BYTES): Promise<{ ext: 'png' | 'jpg'; data: Buffer }> {
  const png = await page.screenshot({ type: 'png', fullPage: true })
  if (png.length <= maxBytes) return { ext: 'png', data: png }
  const jpg = await page.screenshot({ type: 'jpeg', quality: 60, fullPage: true })
  if (jpg.length <= maxBytes) return { ext: 'jpg', data: jpg }
  const { width, height } = await page.evaluate(() => ({ width: document.documentElement.clientWidth, height: document.documentElement.scrollHeight }))
  if (height <= CLIP_HEIGHT) return { ext: 'jpg', data: jpg }
  const clipped = await page.screenshot({ type: 'jpeg', quality: 40, fullPage: true, clip: { x: 0, y: 0, width, height: CLIP_HEIGHT } })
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
