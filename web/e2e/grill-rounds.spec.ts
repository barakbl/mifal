// "Grill me" in the New ticket chat (#1011): a two-round grill answered from the keyboard, at desktop and phone width.
// It runs against the fake agent, so a change in the server's wire shape is caught here.
import { expect, test, type Page } from '@playwright/test'
import { noHorizontalScroll } from './helpers'

// the fake agent (server/src/mifal/runtime/agent_fake.py) asks 8 questions a round, recommends "Keep it simple" and has
// "Handle every edge case" as the runner-up, and says `done` once the prompt holds an earlier round
const PER_ROUND = 8

/** On a phone every button, tab and option inside the grill is at least 44 px high */
async function expectTouchTargets(page: Page) {
  const heights = await page.getByTestId('grill-flow').locator('button, [role="tab"], [role="radio"], input, textarea').evaluateAll((els) =>
    els.filter((e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 })
      .map((e) => ({ id: e.getAttribute('data-testid') ?? e.tagName, h: e.getBoundingClientRect().height })))
  for (const t of heights) expect(t.h, t.id).toBeGreaterThanOrEqual(43.5)
}

async function openGrill(page: Page) {
  await page.goto('/triage?repo=alpha')
  await page.getByTestId('triage-new-ticket').click()
  await page.getByTestId('ticket-title').fill('Grill me from the keyboard')
  await page.getByTestId('ticket-chat-toggle').click()
  // on a phone the skills sit behind one button; on a desktop they are in the bar
  const grill = page.getByRole('button', { name: /^Grill me/ })
  const skills = page.getByRole('button', { name: 'Skills' })
  await expect(grill.or(skills).first()).toBeVisible()
  if (!(await grill.first().isVisible())) await skills.click()
  await grill.first().click()
  await expect(page.getByTestId('grill-flow')).toBeVisible()
}

test.describe('grill rounds', () => {
test.skip(({ isMobile }) => isMobile, 'it sets its own viewport')
for (const vp of [{ name: 'desktop', width: 1280, height: 860 }, { name: '360', width: 360, height: 780 }]) {
  test(`a two-round grill from the keyboard (${vp.name})`, async ({ page }) => {
    await page.setViewportSize({ width: vp.width, height: vp.height })
    await openGrill(page)
    await expect(page.getByTestId('grill-level-in_depth')).toBeChecked()
    expect(await noHorizontalScroll(page)).toBe(true)

    await page.keyboard.press('2')
    await page.keyboard.press('Enter')
    await expect(page.getByTestId('grill-round-header')).toHaveText(`Round 1 · ${PER_ROUND} questions · up to 6 rounds`)
    await expect(page.getByTestId('grill-option-o1')).toBeFocused()
    await expect(page.getByTestId('grill-badge-o1')).toHaveText('Recommended')
    await expect(page.getByTestId('grill-badge-o2')).toHaveText('Runner-up')
    expect(await noHorizontalScroll(page)).toBe(true)
    if (vp.width === 360) await expectTouchTargets(page)

    await page.keyboard.press('Enter') // Q1: the recommended
    await page.keyboard.press('2') // Q2: the runner-up
    await page.keyboard.press('Enter')
    for (let i = 3; i <= PER_ROUND; i++) await page.keyboard.press('Enter') // the rest: the recommended
    await expect(page.getByTestId('grill-tab-review')).toHaveAttribute('aria-selected', 'true')
    expect(await noHorizontalScroll(page)).toBe(true)
    if (vp.width === 360) await expectTouchTargets(page)
    await page.keyboard.press('Escape') // never closes the flow, nor the dialog
    await expect(page.getByTestId('grill-flow')).toBeVisible()
    await page.keyboard.press('Enter') // Send round

    // round 2 is the last one: the fake agent says `done` with it
    await expect(page.getByTestId('grill-round-header')).toHaveText(`Round 2 · ${PER_ROUND} questions · up to 6 rounds`)
    await expect(page.getByTestId('grill-past-toggle-1')).toHaveText(new RegExp(`Round 1 · ${PER_ROUND} answered`))
    for (let i = 1; i <= PER_ROUND; i++) await page.keyboard.press('Enter')
    await page.keyboard.press('Enter') // Send round: the flow finishes by itself

    await expect(page.getByTestId('grill-summary')).toBeVisible()
    await expect(page.getByTestId('grill-summary-round-1').getByTestId('grill-tag'))
      .toHaveText(['Recommended', 'Runner-up', ...Array<string>(PER_ROUND - 2).fill('Recommended')])
    await expect(page.getByTestId('grill-summary-round-2').getByTestId('grill-tag')).toHaveText(Array<string>(PER_ROUND).fill('Recommended'))
    expect(await noHorizontalScroll(page)).toBe(true)
    if (vp.width === 360) await expectTouchTargets(page)
  })
}
})
