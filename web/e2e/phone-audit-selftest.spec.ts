// Self-test of the phone audit's layout rules (docs/phone-audit.md): for each rule one small page that breaks it and
// one that does not, in the engine the rules run in (WebKit). No app, no server: the pages are set with setContent.
import { expect, test, type Page } from '@playwright/test'
import { CONTROL_SELECTOR, POPUP_SELECTOR, measureLayout, measurePopups, type Rule } from './phone-audit-rules'

test.use({ viewport: { width: 466, height: 678 }, hasTouch: true, isMobile: true })

const STYLE = `<style>
  body{margin:0;font:14px/20px system-ui}
  .sr-only{position:absolute;width:1px;height:1px;margin:-1px;padding:0;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}
</style>`

async function layout(page: Page, body: string, rule: Rule, root = ''): Promise<string[]> {
  await page.setContent(`<!doctype html><html style="${root}"><head><meta name="viewport" content="width=device-width,initial-scale=1">${STYLE}</head><body>${body}</body></html>`)
  const found = await page.evaluate(measureLayout, [[], CONTROL_SELECTOR] as const)
  return found.filter((m) => m.rule === rule).map((m) => m.detail)
}

test.describe('off-center', () => {
  test('text at the top of a 44 px box is found', async ({ page }) => {
    const found = await layout(page, '<div role="button" style="height:44px;width:120px">Triage</div>', 'off-center')
    expect(found).toHaveLength(1)
    expect(found[0]).toContain('Triage')
  })
  test('text in the middle of its box passes', async ({ page }) => {
    expect(await layout(page, '<div role="button" style="display:flex;align-items:center;height:44px;width:120px">Triage</div>', 'off-center')).toEqual([])
  })
  test('a label beside an icon is compared with the icon', async ({ page }) => {
    const body = (align: string) => `<button style="display:flex;align-items:${align};height:44px;padding:0 8px;gap:6px;border:0"><svg width="16" height="16" style="align-self:center"><circle cx="8" cy="8" r="7"/></svg><span>Merge</span></button>`
    expect(await layout(page, body('flex-start'), 'off-center')).toHaveLength(1)
    expect(await layout(page, body('center'), 'off-center')).toEqual([])
  })
  test('an icon button whose label is sr-only passes', async ({ page }) => {
    const body = '<button style="display:flex;align-items:center;justify-content:center;width:44px;height:44px;border:0;position:relative"><svg width="16" height="16"><circle cx="8" cy="8" r="7"/></svg><span class="sr-only">Close the dialog</span></button>'
    expect(await layout(page, body, 'off-center')).toEqual([])
  })
})

test.describe('overlap', () => {
  const two = (dx: number) => `<button style="position:absolute;left:10px;top:10px;width:80px;height:44px">One</button><button style="position:absolute;left:${10 + dx}px;top:10px;width:80px;height:44px">Two</button>`
  test('two controls that overlap by 20 px are found', async ({ page }) => {
    const found = await layout(page, two(60), 'overlap')
    expect(found).toHaveLength(1)
    expect(found[0]).toContain('20 x 44')
  })
  test('controls that touch or overlap by 3 px or less pass', async ({ page }) => {
    expect(await layout(page, two(80), 'overlap')).toEqual([])
    expect(await layout(page, two(77), 'overlap')).toEqual([])
  })
  test('a control inside another control passes', async ({ page }) => {
    expect(await layout(page, '<div role="button" style="width:200px;height:60px;padding:4px"><button style="width:50px;height:44px">In</button></div>', 'overlap')).toEqual([])
  })
})

test.describe('popup-outside', () => {
  const menu = (left: number) => `<div role="menu" style="position:fixed;left:${left}px;top:10px;width:120px;height:100px">Item</div>`
  const run = async (page: Page, html: string) => {
    await page.setContent(`<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1">${STYLE}</head><body>${html}</body></html>`)
    return page.evaluate(measurePopups, [POPUP_SELECTOR, 'More'] as const)
  }
  test('a menu cut by the left edge is found', async ({ page }) => {
    const found = await run(page, menu(-50))
    expect(found).toHaveLength(1)
    expect(found[0].rule).toBe('popup-outside')
  })
  test('a menu taller than the screen is found', async ({ page }) => {
    expect(await run(page, '<div role="menu" style="position:fixed;left:10px;top:0;width:120px;height:900px">Item</div>')).toHaveLength(1)
  })
  test('a menu inside the screen passes', async ({ page }) => {
    expect(await run(page, menu(10))).toEqual([])
  })
})

test.describe('safe-area', () => {
  const root = '--safe-top:20px;--safe-right:75px;--safe-bottom:34px;--safe-left:0px'
  test('a fixed button under the status pill is found', async ({ page }) => {
    const found = await layout(page, '<button style="position:fixed;right:0;top:0;width:60px;height:44px">Theme</button>', 'safe-area', root)
    expect(found).toHaveLength(1)
    expect(found[0]).toContain('right')
  })
  test('a fixed tab bar that ignores the bottom inset is found', async ({ page }) => {
    expect(await layout(page, '<button style="position:fixed;left:0;bottom:0;width:60px;height:56px">Tab</button>', 'safe-area', root)).toHaveLength(1)
  })
  test('a first-screen button in the reserved right strip is found', async ({ page }) => {
    expect(await layout(page, '<button style="position:absolute;right:0;top:100px;width:60px;height:44px">Add repo</button>', 'safe-area', root)).toHaveLength(1)
  })
  test('controls clear of the strips pass, and no variables means no check', async ({ page }) => {
    expect(await layout(page, '<button style="position:fixed;right:75px;top:20px;width:60px;height:44px">Theme</button>', 'safe-area', root)).toEqual([])
    expect(await layout(page, '<button style="position:fixed;right:0;top:0;width:60px;height:44px">Theme</button>', 'safe-area')).toEqual([])
  })
})
