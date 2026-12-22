// The Spec-review screenshot helper saves the whole page, not the first window (#1303).
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { test, expect } from '@playwright/test'

test('shoot saves a page that is taller than the window in full', async ({ page }) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'spec-shots-'))
  process.env.MIFAL_SPEC_SHOTS_DIR = dir
  const { shoot, VIEWPORTS } = await import('./spec-shots')
  await page.setContent('<body style="margin:0"><div style="height:3000px">long page</div></body>')
  await shoot(page, 'R1', 'long', 'default', async () => {})
  const png = fs.readFileSync(path.join(dir, 'long--default', 'desktop-light.png'))
  const height = png.readUInt32BE(20) // IHDR: width at 16, height at 20
  const window = VIEWPORTS.find((v) => v.name === 'desktop')!.height
  expect(height).toBeGreaterThan(window)
  expect(height).toBeGreaterThanOrEqual(3000)
})
