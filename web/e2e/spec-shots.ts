// Spec-review screenshots (docs: "Requirements to verify by screenshot"): <screen>--<state>/<viewport>-<theme>.png under
// $MIFAL_SPEC_SHOTS_DIR, listed in index.json (several tests merge into it).
import fs from 'node:fs'
import path from 'node:path'
import type { Page } from '@playwright/test'

export const SHOTS = process.env.MIFAL_SPEC_SHOTS_DIR || 'test-results/spec-shots'
export const VIEWPORTS = [{ name: '360', width: 360, height: 780 }, { name: 'desktop', width: 1280, height: 860 }] as const
export const THEMES = ['light', 'dark'] as const

interface Shot { requirement: string; screen: string; state: string; viewport: string; theme: string; file: string }

function record(shot: Shot) {
  const index = path.join(SHOTS, 'index.json')
  let cur: { shots: Shot[] } = { shots: [] }
  try {
    const parsed = JSON.parse(fs.readFileSync(index, 'utf8')) as { shots?: unknown }
    if (Array.isArray(parsed.shots)) cur = { shots: parsed.shots as Shot[] }
  } catch {
    // missing or unparsable (a half-written file): start again from an empty list
  }
  cur.shots = [...cur.shots.filter((s) => s.file !== shot.file || s.requirement !== shot.requirement), shot]
  const tmp = `${index}.${process.pid}.tmp`
  fs.writeFileSync(tmp, JSON.stringify(cur, null, 1))
  fs.renameSync(tmp, index)
}

/** One screenshot per viewport and theme; `ready` runs after each resize and must wait for what the shot shows. */
export async function shoot(page: Page, requirement: string | string[], screen: string, state: string, ready: () => Promise<void>) {
  for (const v of VIEWPORTS) {
    for (const theme of THEMES) {
      await page.setViewportSize({ width: v.width, height: v.height })
      await page.emulateMedia({ colorScheme: theme })
      await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
      await ready()
      await page.waitForFunction(() => document.getAnimations().every((a) => a.effect?.getComputedTiming().iterations === Infinity || a.playState === 'finished'))
      const file = `${screen}--${state}/${v.name}-${theme}.png`
      fs.mkdirSync(path.dirname(path.join(SHOTS, file)), { recursive: true })
      await page.screenshot({ path: path.join(SHOTS, file), fullPage: true }) // the whole page, not the first window (#1303)
      for (const r of Array.isArray(requirement) ? requirement : [requirement]) record({ requirement: r, screen, state, viewport: v.name, theme, file }) // one picture can show several requirements
    }
  }
}
