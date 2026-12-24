import { test, expect } from '@playwright/test'
import { addFakeIssue, api, card, createWorkflow, deleteWorkflow, setActive, wp } from './helpers'

// Two active workflows in alpha (`default` and `security`), each with its own board. This spec owns the extra fake
// issues 101-105 and runs serially: every test builds on the shared alpha repo.
test.describe.configure({ mode: 'serial' })
test.describe('workflows (boards, claims, drain)', () => {
  test.skip(({ isMobile }) => isMobile, 'desktop')

  // A board's Backlog lists only claimed tickets (#522); these specs use unclaimed fake issues, so both boards list
  // every open ticket (`backlog: all`) for the duration.
  const BOARDS = ['default', 'security']
  test.beforeAll(async ({ request }) => {
    for (const id of BOARDS) {
      const res = await request.patch(`${api()}/workflows/${id}`, { data: { backlog: 'all' } })
      expect(res.status(), await res.text()).toBe(200)
    }
  })
  test.afterAll(async ({ request }) => {
    for (const id of BOARDS) await request.patch(`${api()}/workflows/${id}`, { data: { backlog: 'labeled' } })
  })

  test('the tab strip switches between the boards of the active workflows', async ({ page }) => {
    addFakeIssue(105, 'Security board backlog issue') // ours, so no other spec moves it
    await page.goto(wp('default'))
    const tabs = page.getByTestId('workflow-tabs')
    await expect(tabs).toBeVisible()
    await expect(page.getByTestId('workflow-tab-default')).toHaveAttribute('aria-selected', 'true')
    await expect(page.getByTestId('workflow-tab-security')).toBeVisible()
    await expect(page.getByTestId('new-workflow-tab')).toHaveCount(0)
    await expect(card(page, 2)).toBeVisible()

    await page.getByTestId('workflow-tab-security').click()
    await expect(page).toHaveURL(/\/r\/alpha\/w\/security$/)
    await expect(page.getByTestId('workflow-tab-security')).toHaveAttribute('aria-selected', 'true')
    await expect(page.getByTestId('active-workflow-chip')).toContainText('Security')
    await expect(page.getByTestId('column-backlog')).toBeVisible()
    await expect(card(page, 105)).toBeVisible({ timeout: 20_000 }) // `backlog: all` lists unclaimed issues (#105 is ours and nobody claims it)

    await page.getByTestId('workflow-tab-default').click()
    await expect(page).toHaveURL(/\/r\/alpha\/w\/default$/)
    await expect(page.getByTestId('active-workflow-chip')).toContainText('Development')
  })

  test('/r/alpha opens the last used board', async ({ page }) => {
    await page.goto(wp('security'))
    await expect(page.getByTestId('workflow-tab-security')).toHaveAttribute('aria-selected', 'true')
    await page.goto('/r/alpha')
    await expect(page).toHaveURL(/\/r\/alpha\/w\/security$/)
  })

  test('claims: Move to workflow…, then Return to backlog', async ({ page }) => {
    test.setTimeout(90_000)
    const slow = expect.configure({ timeout: 20_000 })
    addFakeIssue(101, 'Claim isolation issue')
    await page.goto(wp('default'))
    await slow(card(page, 101)).toHaveAttribute('data-column', 'backlog', { timeout: 20_000 })
    await page.getByTestId('workflow-tab-security').click()
    await slow(card(page, 101)).toHaveAttribute('data-column', 'backlog')
    await slow(page.getByTestId('claimed-101')).toHaveCount(0)

    // claim it for security from the default board
    await page.getByTestId('workflow-tab-default').click()
    await card(page, 101).hover()
    await page.getByTestId('card-menu-101').click()
    await page.getByTestId('action-move_workflow').click()
    await page.getByTestId('move-to-security').click()
    await slow(card(page, 101)).toHaveCount(0) // claimed by the other workflow: gone from this backlog

    await page.getByTestId('workflow-tab-security').click()
    await slow(card(page, 101)).toHaveAttribute('data-column', 'backlog')
    await slow(page.getByTestId('claimed-101')).toBeVisible()

    // Back to Triage clears the claim: it shows unclaimed in both boards again
    await card(page, 101).hover()
    await page.getByTestId('card-menu-101').click()
    await page.getByTestId('action-back_to_triage').click()
    await slow(page.getByTestId('claimed-101')).toHaveCount(0)
    await slow(card(page, 101)).toBeVisible()
    await page.getByTestId('workflow-tab-default').click()
    await slow(card(page, 101)).toHaveAttribute('data-column', 'backlog')
  })

  test('claim isolation: Ready on default removes the issue from the security backlog', async ({ page, request }) => {
    test.setTimeout(90_000)
    addFakeIssue(102, 'Ready isolation issue')
    await page.goto(wp('security'))
    await expect(card(page, 102)).toHaveAttribute('data-column', 'backlog', { timeout: 20_000 })

    const res = await request.post(`${api()}/issues/102/move`, { data: { to: 'ready', workflow: 'default' } })
    expect(res.status(), await res.text()).toBe(200)
    await expect(card(page, 102)).toHaveCount(0, { timeout: 15_000 }) // not in security any more

    await page.getByTestId('workflow-tab-default').click()
    await expect(card(page, 102)).toBeVisible()
    await expect(card(page, 102)).not.toHaveAttribute('data-column', 'backlog')
    // claimed by default: moving it to Ready on security is refused
    const again = await request.post(`${api()}/issues/102/move`, { data: { to: 'ready', workflow: 'security' } })
    expect(again.status()).toBe(409)
    // the run belongs to default's active version
    await expect
      .poll(async () => ((await (await request.get(`${api()}/runs?ticket=102`)).json()) as { workflow_id?: string }[])[0]?.workflow_id, { timeout: 30_000 })
      .toBe('default')
  })

  test('deactivating asks first (drain), removes the tab and returns claimed issues; activating brings it back', async ({ page, request }) => {
    test.setTimeout(90_000)
    const id = await createWorkflow(request, 'template', 'drain')
    try {
      await setActive(request, id, 1)
      addFakeIssue(103, 'Drain me')
      await page.goto(wp('default'))
      await expect(card(page, 103)).toHaveAttribute('data-column', 'backlog', { timeout: 20_000 })
      await expect(page.getByTestId(`workflow-tab-${id}`)).toBeVisible()
      const claim = await request.post(`${api()}/issues/103/claim`, { data: { workflow: id } })
      expect(claim.status(), await claim.text()).toBe(204)
      await expect(card(page, 103)).toHaveCount(0)

      await page.goto('/r/alpha/workflows')
      const wcard = page.locator(`[data-testid="workflow-card"][data-id="${id}"]`)
      await expect(wcard.getByTestId('active-badge')).toBeVisible()
      await wcard.getByTestId('workflow-card-menu').click()
      await page.getByTestId('menu-deactivate').click()
      const dialog = page.getByTestId('deactivate-dialog')
      await expect(dialog).toBeVisible()
      await expect(dialog.getByTestId('deactivate-effects').first()).toBeVisible()
      // cancel changes nothing
      await dialog.getByRole('button', { name: /cancel|keep/i }).click()
      await expect(dialog).toHaveCount(0)
      await expect(wcard.getByTestId('active-badge')).toBeVisible()

      await wcard.getByTestId('workflow-card-menu').click()
      await page.getByTestId('menu-deactivate').click()
      await page.getByTestId('deactivate-confirm').click()
      await expect(wcard.getByTestId('inactive-badge')).toBeVisible({ timeout: 30_000 })

      // its tab is gone and the claimed issue is back in the backlog, unclaimed
      await page.goto(wp('default'))
      await expect(page.getByTestId(`workflow-tab-${id}`)).toHaveCount(0)
      await expect(card(page, 103)).toHaveAttribute('data-column', 'backlog')
      await page.goto(wp(id))
      await expect(page.getByTestId('workflow-inactive')).toBeVisible()

      await page.getByTestId('activate-latest').click()
      await expect(page.getByTestId(`workflow-tab-${id}`)).toHaveAttribute('aria-selected', 'true')
      await expect(page.getByTestId('column-backlog')).toBeVisible()
    } finally {
      await deleteWorkflow(request, id)
    }
  })

  test('unknown workflow board shows a not-found state', async ({ page }) => {
    await page.goto(wp('no-such-workflow'))
    await expect(page.getByTestId('workflow-missing')).toBeVisible()
    await page.getByTestId('open-workflows').click()
    await expect(page).toHaveURL(/\/r\/alpha\/workflows$/)
  })
})
