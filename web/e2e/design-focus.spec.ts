// The focus view of the design studio, end to end with the fake agent and the fake GitHub: the full-screen page in a new tab
// (phone 360 / desktop, theme, a screen and state, the inspector's Ask and Request change, a chat suggestion → Add to
// changes → approve → Apply → the frame shows the new version), then the same layout at 360 px. Issue 61 belongs to this spec.
import { expect, test, type Page } from '@playwright/test'
import { addFakeIssue, api, createWorkflow, noHorizontalScroll, rp, setActive } from './helpers'

const ISSUE = 61
const BRIEF = '# Gadget list\n<!-- has-ui: true -->\n\n## Goals\n- Find a gadget fast\n\n## Screens\n- **Main screen**: the list\n  - Empty\n  - Error\n\n## Constraints\n- Works on mobile\n'
const frame = (page: Page) => page.frameLocator('[data-testid=demo-frame]')
const demoUrl = (page: Page) => page.frames().find((f) => f.url().includes('/design/demo/'))?.url() ?? ''

test.describe('design focus view', () => {
  test.skip(({ isMobile }) => isMobile, 'one run on the desktop project; it resizes to 360 px itself')

  test('open full screen → view, theme, state → inspector → suggestion → apply → the new version, then 360 px', async ({ page, request, context }) => {
    test.setTimeout(240_000)
    addFakeIssue(ISSUE, 'Design the gadget list again', ['enhancement'])
    const wf = await createWorkflow(request, 'template', 'design', 'alpha', 'design')
    await setActive(request, wf, 1)
    await expect.poll(async () => (await request.post(`${api()}/issues/${ISSUE}/move`, { data: { to: 'ready', workflow: wf } })).status(), { timeout: 30_000 }).toBeLessThan(300)
    await expect.poll(async () => {
      const res = await request.get(`${api()}/issues/${ISSUE}/design`)
      return res.ok() ? ((await res.json()) as { status: string }).status : res.status()
    }, { timeout: 60_000 }).toBe('waiting')
    const approved = await request.post(`${api()}/issues/${ISSUE}/design/brief/approve`, { data: { markdown: BRIEF, has_ui: true } })
    expect(approved.status(), await approved.text()).toBeLessThan(300)
    const started = await request.post(`${api()}/issues/${ISSUE}/design/options`, { data: { options: [{ name: 'Plain list', direction: 'A plain list' }] } })
    expect(started.status(), await started.text()).toBeLessThan(300)
    await expect.poll(async () => {
      const res = await request.get(`${api()}/issues/${ISSUE}/design/options/a`)
      const o = res.ok() ? ((await res.json()) as { versions: unknown[]; building: unknown; failed: unknown }) : null
      return o !== null && o.versions.length > 0 && !o.building ? 'built' : `${res.status()} ${JSON.stringify(o)}`
    }, { timeout: 90_000 }).toBe('built')

    // the studio page is the overview: a link opens the focus view in a new tab
    await page.goto(rp(`/design/${ISSUE}`))
    await expect(page.locator('section[data-testid="screens-list"]')).toContainText('Main screen · Error')
    await expect(page.getByTestId('chat-dock')).toBeVisible()
    const [tab] = await Promise.all([context.waitForEvent('page'), page.getByTestId('open-focus').click()])
    await tab.waitForLoadState()
    await expect(tab).toHaveURL(/\/design\/61\/view\?option=a&version=v1$/)
    const view = tab

    // the sandbox is the studio page's: scripts only, and the server's CSP is the same
    const demo = view.getByTestId('demo-frame')
    await expect(demo).toBeVisible({ timeout: 30_000 })
    expect(await demo.getAttribute('sandbox')).toBe('allow-scripts allow-forms')
    const src = (await demo.getAttribute('src'))!
    const served = await request.get(src.split('#')[0])
    expect(served.headers()['content-security-policy']).toContain('sandbox allow-scripts allow-forms')
    expect(served.headers()['content-security-policy']).not.toContain('allow-same-origin')

    // phone: a 360 px frame centred; desktop: it fills the window
    await expect(view.getByTestId('focus-area')).toHaveAttribute('data-view', 'phone')
    await expect.poll(async () => Math.round((await view.getByTestId('focus-frame-box').boundingBox())?.width ?? 0)).toBe(360)
    await view.getByTestId('view-desktop').click()
    await expect.poll(async () => (await view.getByTestId('focus-frame-box').boundingBox())?.width ?? 0).toBeGreaterThan(700)
    await expect(view).toHaveURL(/view=desktop/)

    // the iPhone sizes (#1377): a fixed frame (466 x 678, 951 x 669 px) centred and scaled down to fit the window, in the URL
    for (const [id, width] of [['iphone-closed', 466], ['iphone-open', 951]] as const) {
      await view.getByTestId(`view-${id}`).click()
      await expect(view.getByTestId('focus-area')).toHaveAttribute('data-view', id)
      await expect(view).toHaveURL(new RegExp(`view=${id}`))
      await expect.poll(async () => view.getByTestId('demo-frame').evaluate((f) => (f as HTMLElement).style.width)).toBe(`${width}px`)
      const box = (await view.getByTestId('focus-frame-box').boundingBox())!
      const area = (await view.getByTestId('focus-area').boundingBox())!
      expect(box.width).toBeLessThanOrEqual(area.width + 1)
      expect(box.height).toBeLessThanOrEqual(area.height + 1)
      expect(Math.abs(box.x + box.width / 2 - (area.x + area.width / 2))).toBeLessThan(2) // centred
    }
    await view.getByTestId('view-desktop').click()

    // theme: the demo follows it (mifal's page script flips the demo's own prefers-color-scheme rules)
    await view.getByTestId('theme-dark').click()
    await expect(view).toHaveURL(/theme=dark/)
    await expect(view.frameLocator('[data-testid=demo-frame]').locator('html')).toHaveAttribute('data-theme', 'dark')
    await expect.poll(() => view.frameLocator('[data-testid=demo-frame]').locator('body').evaluate((b) => getComputedStyle(b).backgroundColor)).toBe('rgb(17, 17, 17)')
    await view.getByTestId('theme-light').click()
    await expect.poll(() => view.frameLocator('[data-testid=demo-frame]').locator('body').evaluate((b) => getComputedStyle(b).backgroundColor)).toBe('rgb(255, 255, 255)')

    // jump to a state: the frame's hash changes, the page does not reload; the link reopens the same view
    await view.getByTestId('screen-picker').selectOption({ label: 'Main screen · Error' })
    await expect.poll(() => demoUrl(view)).toContain('#screen=main-screen&state=error')
    await expect(view).toHaveURL(/screen=Main\+screen&state=Error/)
    await view.getByTestId('theme-dark').click()
    await view.reload()
    await expect(view.getByTestId('theme-dark')).toHaveAttribute('aria-pressed', 'true')
    await expect(view.getByTestId('view-desktop')).toHaveAttribute('aria-pressed', 'true')
    await expect(view.getByTestId('screen-picker')).toHaveValue('1')
    await expect.poll(() => demoUrl(view)).toContain('#screen=main-screen&state=error')
    await view.getByTestId('theme-light').click()
    await view.getByTestId('view-phone').click()

    // the inspector: Ask puts the element into a chat message, Request change makes an approved item at that element
    await view.getByTestId('inspect-toggle').click()
    await frame(view).locator('body').click({ position: { x: 40, y: 40 } })
    await expect(view.getByTestId('inspector-box')).toBeVisible()
    await view.getByTestId('inspector-text').fill('Why is this here?')
    await view.getByTestId('inspector-ask').click()
    await expect(view.getByTestId('chat-panel')).toContainText('Why is this here?', { timeout: 60_000 })
    await expect(view.locator('[data-testid^="chat-element-"]').first()).toContainText('Main screen · Error · phone · light')
    await frame(view).locator('body').click({ position: { x: 40, y: 40 } })
    await view.getByTestId('inspector-text').fill('Make this heading bigger')
    await view.getByTestId('inspector-request').click()
    await expect(view.getByTestId('changes-panel')).toContainText('Make this heading bigger')
    await expect(view.getByTestId('changes-panel').locator('li', { hasText: 'Make this heading bigger' })).toContainText('Approved')
    await expect(view.getByTestId('apply-changes')).toContainText('1 approved')

    // a chat suggestion: one editable line; nothing is added without the click
    await view.getByTestId('panel-tab-chat').click()
    await view.getByTestId('chat-input').fill('Please suggest a calmer header [fake:suggest]')
    await view.getByTestId('chat-send').click()
    const line = view.locator('[data-testid^="suggestion-text-"]').first()
    await expect(line).toBeVisible({ timeout: 60_000 })
    await expect(view.getByTestId('apply-changes')).toHaveCount(0) // the Changes tab is not open
    await line.fill('Make the heading calmer')
    await view.locator('[data-testid^="suggestion-add-"]').first().click()
    await expect(view.locator('[data-testid^="suggestion-add-"]').first()).toContainText('Added')
    await expect(view.getByTestId('panel-tab-changes')).toContainText('(2)') // the list has it; the chat stays open
    await view.getByTestId('panel-tab-changes').click()
    await expect(view.getByTestId('apply-changes')).toContainText('1 approved') // the suggestion waits for a decision
    const item = view.getByTestId('changes-panel').locator('li', { hasText: 'Make the heading calmer' })
    await expect(item).toContainText('To decide')
    await item.getByRole('button', { name: 'Approve' }).click()
    await expect(view.getByTestId('apply-changes')).toContainText('2 approved')

    // Apply: the frame moves to the new version
    await view.getByTestId('apply-changes').click()
    await expect(view.getByTestId('focus-version')).toHaveValue('v2', { timeout: 90_000 })
    await expect(view).toHaveURL(/version=v2/)
    await expect(view.getByTestId('demo-frame')).toHaveAttribute('src', /\/a\/v2\/index\.html/)

    // the same view at 360 px: no sideways scroll, 44 px targets, the panel as a bottom sheet, the toolbar in a menu
    await view.setViewportSize({ width: 360, height: 740 })
    await expect(view.getByTestId('focus-side')).toHaveCount(0)
    await expect(view.getByTestId('sheet-handle')).toBeVisible()
    expect(await noHorizontalScroll(view)).toBe(true)
    await expectTouchSized(view, ['sheet-handle', 'focus-more-actions', 'inspect-toggle', 'screen-picker', 'focus-back'])
    await view.getByTestId('focus-more-actions').click()
    await expect(view.getByTestId('focus-view-desktop-menu')).toBeVisible()
    await expect(view.getByTestId('focus-view-iphone-closed-menu')).toBeVisible()
    await expect(view.getByTestId('focus-view-iphone-open-menu')).toBeVisible()
    await expect(view.getByTestId('focus-theme-toggle-menu')).toBeVisible()
    await view.getByTestId('focus-view-desktop-menu').click() // Desktop view: 1280 px scaled to fit
    await expect(view.getByTestId('focus-area')).toHaveAttribute('data-view', 'desktop')
    await expect.poll(async () => (await view.getByTestId('demo-frame').evaluate((f) => (f as HTMLElement).style.width))).toBe('1280px')
    expect(await noHorizontalScroll(view)).toBe(true)
    await view.getByTestId('focus-more-actions').click()
    await view.getByTestId('focus-view-phone-menu').click() // back to Phone view
    await expect(view.getByTestId('focus-area')).toHaveAttribute('data-view', 'phone')
    await expect(view.getByTestId('focus-view-phone-menu')).toBeHidden()
    await view.getByTestId('sheet-handle').click()
    await expect(view.getByTestId('changes-panel')).toBeVisible() // the tab it was on
    await expectTouchSized(view, ['panel-tab-chat', 'panel-tab-changes'])
    await view.getByTestId('panel-tab-chat').click()
    await expect(view.getByTestId('chat-panel')).toBeVisible()
    await expectTouchSized(view, ['chat-send'])
    await expect(view.getByTestId('focus-sheet')).toHaveAttribute('data-open', 'true')
    expect(await noHorizontalScroll(view)).toBe(true)
    await view.getByTestId('sheet-handle').click()
    await expect(view.getByTestId('inspect-toggle')).toHaveAttribute('aria-pressed', 'true') // still on
    await frame(view).locator('body').click({ position: { x: 40, y: 40 } })
    await expect(view.getByTestId('inspector-box')).toBeVisible()
    await expectTouchSized(view, ['inspector-ask', 'inspector-request'])
    expect(await noHorizontalScroll(view)).toBe(true)

    // iPhone open on a 360 px window: the 951 px frame is scaled to fit, and a change made there keeps its size
    await view.getByTestId('inspector-text').fill('Keep the menu on the screen')
    await view.getByTestId('focus-more-actions').click()
    await view.getByTestId('focus-view-iphone-open-menu').click()
    await expect(view.getByTestId('focus-area')).toHaveAttribute('data-view', 'iphone-open')
    await expect.poll(async () => view.getByTestId('demo-frame').evaluate((f) => (f as HTMLElement).style.width)).toBe('951px')
    await expect.poll(async () => Math.round((await view.getByTestId('focus-frame-box').boundingBox())?.width ?? 0)).toBeLessThanOrEqual(360)
    expect(await noHorizontalScroll(view)).toBe(true)
    await view.getByTestId('inspector-request').click()
    await expect(view.getByTestId('changes-panel')).toContainText('Keep the menu on the screen')
    await expect(view.getByTestId('changes-panel').locator('li', { hasText: 'Keep the menu on the screen' })).toContainText('iPhone open')
  })
})

/** Every named control is at least 44 px high (and inside the viewport width). */
async function expectTouchSized(page: Page, ids: string[]) {
  for (const id of ids) {
    const target = page.getByTestId(id).first()
    await expect.poll(async () => (await target.boundingBox())?.height ?? 0, { message: `${id} height`, timeout: 5_000 }).toBeGreaterThanOrEqual(43.5)
    const box = (await target.boundingBox())!
    expect(box.x + box.width, id).toBeLessThanOrEqual(361)
  }
}
