// Self-test of the phone audit's layout rules (docs/phone-audit.md): for each rule one small page that breaks it and
// one that does not, in the engine the rules run in (WebKit). No app, no server: the pages are set with setContent.
import { expect, test, type Page } from '@playwright/test'
import { CENTRED_POPUP_SELECTOR, CONTROL_SELECTOR, POPUP_SELECTOR, measureClipped, measureLayout, measurePopups, measureSideways, measureTargets, type Rule } from './phone-audit-rules'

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
  test('a menu cut by the edge is found when the body hides sideways overflow (the app does)', async ({ page }) => {
    await page.setContent(`<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1">${STYLE}<style>body{overflow-x:hidden}</style></head><body>${menu(-50)}</body></html>`)
    const found = await page.evaluate(measurePopups, [POPUP_SELECTOR, 'More'] as const)
    expect(found.map((m) => m.rule)).toEqual(['popup-outside'])
  })
  test('a menu cut off inside a page wrapper with overflow hidden is still found', async ({ page }) => {
    const found = await run(page, `<div style="overflow:hidden;height:100vh;position:relative">${menu(-50)}</div>`)
    expect(found.map((m) => m.rule)).toEqual(['popup-outside'])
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

test.describe('popup-off-center (#1376)', () => {
  const dialog = (left: number, width = 200) => `<div role="dialog" data-slot="dialog-content" style="position:fixed;left:${left}px;top:100px;width:${width}px;height:120px">Dialog</div>`
  const run = async (page: Page, html: string, safe?: { left: number; right: number }) => {
    await page.setContent(`<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1">${STYLE}</head><body>${html}</body></html>`)
    return page.evaluate(measurePopups, [POPUP_SELECTOR, 'New ticket', CENTRED_POPUP_SELECTOR, safe] as const)
  }
  test('a dialog pushed to the left is found', async ({ page }) => {
    const found = await run(page, dialog(10))
    expect(found.map((m) => m.rule)).toEqual(['popup-off-center'])
    expect(found[0].detail).toContain('New ticket')
  })
  test('a dialog in the middle of the screen passes (4 px of slack)', async ({ page }) => {
    expect(await run(page, dialog(133))).toEqual([]) // 466 wide: (466 - 200) / 2 = 133
    expect(await run(page, dialog(137))).toEqual([])
    expect(await run(page, dialog(139))).toHaveLength(1)
  })
  test('a dialog in the middle of the safe area passes too', async ({ page }) => {
    expect(await run(page, dialog(95), { left: 0, right: 75 })).toEqual([]) // the safe area is 0-391 wide: middle 195.5
  })
  test('a sheet or a menu hangs on an edge and is not asked to be centred', async ({ page }) => {
    expect(await run(page, '<div role="dialog" data-slot="sheet-content" style="position:fixed;left:0;bottom:0;width:300px;height:100px">Sheet</div>')).toEqual([])
  })
  test('a dialog wider than the screen is outside, and centred or not', async ({ page }) => {
    const found = await run(page, dialog(-17, 500)) // centred (466 - 500) / 2, but wider than the screen
    expect(found.map((m) => m.rule)).toEqual(['popup-outside'])
  })
})

test.describe('rules scoped to an open popup (#1376)', () => {
  const page2 = `<button style="width:20px;height:20px">Behind</button><div role="dialog" id="pop"><button style="width:20px;height:20px">Inside</button></div>`
  test('a small button behind the popup is not counted, one inside is', async ({ page }) => {
    await page.setContent(`<!doctype html><html><head>${STYLE}</head><body>${page2}</body></html>`)
    const all = await page.evaluate(measureTargets, [[], null] as const)
    const scoped = await page.evaluate(measureTargets, [[], '[role="dialog"]'] as const)
    expect(all).toHaveLength(2)
    expect(scoped).toHaveLength(1)
    expect(scoped[0].detail).toContain('Inside')
  })
  test('cut text and layout are scoped the same way', async ({ page }) => {
    const cut = (t: string) => `<div style="width:40px;height:20px;overflow:hidden;white-space:nowrap">${t}</div>`
    await page.setContent(`<!doctype html><html><head>${STYLE}</head><body>${cut('Behind the popup text')}<div role="dialog">${cut('Inside the popup text')}</div></body></html>`)
    expect(await page.evaluate(measureClipped, null)).toHaveLength(2)
    const scoped = await page.evaluate(measureClipped, '[role="dialog"]')
    expect(scoped).toHaveLength(1)
    expect(scoped[0].detail).toContain('Inside')
    await page.setContent(`<!doctype html><html><head>${STYLE}</head><body><div role="button" style="height:44px;width:120px">Behind</div><div role="dialog"><div role="button" style="height:44px;width:120px">Inside</div></div></body></html>`)
    const found = await page.evaluate(measureLayout, [[], CONTROL_SELECTOR, '[role="dialog"]'] as const)
    expect(found.filter((m) => m.rule === 'off-center').map((m) => m.detail)).toHaveLength(1)
  })
})

test.describe('the editor canvas and sticky navs (#1376)', () => {
  test('a node far off the screen in the pannable canvas is not sideways scroll; the same node in a plain page is', async ({ page }) => {
    const node = '<div style="position:absolute;left:3000px;top:10px;width:190px;height:60px">Far node</div>'
    await page.setContent(`<!doctype html><html><head>${STYLE}</head><body><div style="overflow:hidden;height:100px"><div class="react-flow__viewport" style="position:relative">${node}</div></div></body></html>`)
    expect(await page.evaluate(measureSideways)).toEqual([])
    await page.setContent(`<!doctype html><html><head>${STYLE}</head><body><div style="overflow:hidden;height:100px"><div style="position:relative">${node}</div></div></body></html>`)
    expect((await page.evaluate(measureSideways)).map((m) => m.rule)).toEqual(['sideways-scroll'])
  })
  const root = '--safe-top:20px;--safe-right:75px;--safe-bottom:34px;--safe-left:0px'
  test('a side nav that sticks at the top and is taller than the screen is in the flow: no bottom strip', async ({ page }) => {
    const nav = '<nav style="position:sticky;top:96px;height:900px"><button style="display:block;height:44px;margin-top:600px">Last section</button></nav>'
    expect(await layout(page, nav, 'safe-area', root)).toEqual([])
  })
  test('a sticky save bar with a bottom offset is pinned: its buttons keep out of the bottom strip', async ({ page }) => {
    expect(await layout(page, '<div style="height:1500px"></div><div style="position:sticky;bottom:0"><button style="width:80px;height:44px">Save</button></div>', 'safe-area', root)).toHaveLength(1)
  })
  test('a control half out of a scroller has no middle of its own', async ({ page }) => {
    const list = '<div style="height:60px;overflow-y:auto"><div style="height:40px">One</div><div role="button" style="height:44px;width:100px">Cut by the list</div></div>'
    expect(await layout(page, list, 'off-center')).toEqual([])
  })
})

test.describe('a label wider than its button (#1376)', () => {
  const row = (btn: string) => `<div style="display:flex;width:200px;gap:4px"><div style="flex:1 1 100px">Summary</div>${btn}</div>`
  test('a squeezed flex button whose label spills out is found', async ({ page }) => {
    await page.setContent(`<!doctype html><html><head>${STYLE}</head><body>${row('<button style="flex:1 1 0;min-width:44px;white-space:nowrap;overflow:visible">Merge 3 notes now</button>')}</body></html>`)
    const found = await page.evaluate(measureClipped, null)
    expect(found).toHaveLength(1)
    expect(found[0].detail).toContain('Merge 3 notes now')
  })
  test('a label wrapped in an inline span still spills out', async ({ page }) => {
    await page.setContent(`<!doctype html><html><head>${STYLE}</head><body>${row('<button style="flex:1 1 0;min-width:44px;white-space:nowrap;overflow:visible"><span>Merge 3 notes now</span></button>')}</body></html>`)
    const found = await page.evaluate(measureClipped, null)
    expect(found).toHaveLength(1)
  })
  test('a button that holds its label passes', async ({ page }) => {
    await page.setContent(`<!doctype html><html><head>${STYLE}</head><body>${row('<button style="flex:none;white-space:nowrap">Merge 3 notes now</button>')}</body></html>`)
    expect(await page.evaluate(measureClipped, null)).toEqual([])
  })
  test('an absolute hit area that is wider than the button is not a spilling label', async ({ page }) => {
    await page.setContent(`<!doctype html><html><head>${STYLE}</head><body><button style="position:relative;width:22px;border:0">—<span style="position:absolute;left:-20px;width:60px;height:10px"></span></button></body></html>`)
    expect(await page.evaluate(measureClipped, null)).toEqual([])
  })
  test('a label cut by an ellipsis line further out is judged by that line, not by the control', async ({ page }) => {
    await page.setContent(`<!doctype html><html><head>${STYLE}</head><body><p style="width:100px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap"><span role="button" tabindex="0">A long subtitle that is shown whole in a hint</span></p></body></html>`)
    expect(await page.evaluate(measureClipped, null)).toEqual([])
  })
})
