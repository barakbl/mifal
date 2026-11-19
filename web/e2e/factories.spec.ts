import { test, expect } from '@playwright/test'
import { createFactory, uniqueName, deleteFactory, api, rp } from './helpers'

test.describe('factories page', () => {
  test('lists factories including the seeded default', async ({ page }) => {
    await page.goto(rp('/factories'))
    await expect(page.getByTestId('new-factory-button')).toBeVisible()
    await expect(page.locator('[data-testid="factory-card"][data-name="default"]')).toBeVisible()
  })

  test('create from template navigates to the editor', async ({ page, request }) => {
    const name = uniqueName('tpl')
    await page.goto(rp('/factories'))
    await page.getByTestId('new-factory-button').click()
    await page.getByTestId('new-factory-name').fill(name)
    await page.getByTestId('new-factory-source-template').click()
    await page.getByTestId('new-factory-submit').click()
    await expect(page).toHaveURL(new RegExp(`/f/${name}$`))
    await expect(page.getByTestId('editor-canvas')).toBeVisible()
    await expect(page.locator('[data-testid^="node-"]')).toHaveCount(11)
    await deleteFactory(request, name)
  })

  test('create empty factory', async ({ page, request }) => {
    const name = uniqueName('empty')
    await page.goto(rp('/factories'))
    await page.getByTestId('new-factory-button').click()
    await page.getByTestId('new-factory-name').fill(name)
    await page.getByTestId('new-factory-source-empty').click()
    await page.getByTestId('new-factory-submit').click()
    await expect(page).toHaveURL(new RegExp(`/f/${name}$`))
    await expect(page.getByTestId('editor-canvas')).toContainText(/empty/i)
    await expect(page.locator('[data-testid^="node-"]')).toHaveCount(0)
    await deleteFactory(request, name)
  })

  test('shows a validation error for an invalid or taken name', async ({ page }) => {
    await page.goto(rp('/factories'))
    await page.getByTestId('new-factory-button').click()
    await page.getByTestId('new-factory-name').fill('bad name!')
    await expect(page.getByRole('dialog')).toContainText(/letters|invalid|characters/i)
    await expect(page.getByTestId('new-factory-submit')).toBeDisabled()
    await page.getByTestId('new-factory-name').fill('default')
    await expect(page.getByRole('dialog')).toContainText(/already exists|taken/i)
    await expect(page.getByTestId('new-factory-submit')).toBeDisabled()
  })

  test('duplicate and delete with confirm', async ({ page, request }) => {
    const name = await createFactory(request)
    await page.goto(rp('/factories'))
    const card = page.locator(`[data-testid="factory-card"][data-name="${name}"]`)
    await expect(card).toBeVisible()

    await card.getByTestId('factory-card-menu').click()
    await page.getByRole('menuitem', { name: /duplicate/i }).click()
    const copy = uniqueName('copy')
    await page.getByTestId('new-factory-name').fill(copy)
    await page.getByTestId('new-factory-submit').click()
    await expect.poll(async () => (await request.get(`${api()}/factories/${copy}`)).status()).toBe(200)
    const dup = await (await request.get(`${api()}/factories/${copy}`)).json()
    const src = await (await request.get(`${api()}/factories/${name}`)).json()
    expect(dup.factory.nodes).toEqual(src.factory.nodes)

    await page.goto(rp('/factories'))
    const card2 = page.locator(`[data-testid="factory-card"][data-name="${name}"]`)
    await card2.getByTestId('factory-card-menu').click()
    await page.getByRole('menuitem', { name: /delete/i }).click()
    // Destructive actions go through an AlertDialog.
    await expect(page.getByRole('alertdialog')).toBeVisible()
    await page.getByTestId('confirm-delete').click()
    await expect(card2).toHaveCount(0)
    expect((await request.get(`${api()}/factories/${name}`)).status()).toBe(404)
    await deleteFactory(request, copy)
  })

  test('command palette opens with ⌘K and runs a command', async ({ page, request }) => {
    await page.goto(rp('/factories'))
    await expect(page.getByTestId('new-factory-button')).toBeVisible()
    await page.keyboard.press('ControlOrMeta+k')
    const input = page.getByTestId('command-input')
    await expect(input).toBeVisible()
    await input.fill('New factory')
    // The command list can re-render while typing (issue commands load once the palette opens), so wait for the
    // exact option to be the active one before pressing Enter.
    const newOption = page.getByRole('option', { name: /^New factory/ })
    await expect(newOption).toHaveAttribute('aria-selected', 'true')
    await page.keyboard.press('Enter')
    await expect(page.getByTestId('new-factory-name')).toBeVisible()
    await page.keyboard.press('Escape')

    // switch factory from the palette
    const name = await createFactory(request)
    await page.reload()
    await expect(page.locator(`[data-testid="factory-card"][data-name="${name}"]`)).toBeVisible()
    await page.keyboard.press('ControlOrMeta+k')
    await page.getByTestId('command-input').fill(`Open factory: ${name}`)
    await page.getByRole('option', { name: `Open factory: ${name}`, exact: true }).click()
    await expect(page).toHaveURL(new RegExp(`/f/${name}$`))
    await deleteFactory(request, name)
  })

  test('unknown routes show a 404 page with a way back', async ({ page }) => {
    await page.goto(rp('/nope/nothing-here'))
    await expect(page.getByRole('heading', { name: /not found/i })).toBeVisible()
    await page.locator('main').getByRole('link', { name: 'Board' }).click()
    await expect(page).toHaveURL(/\/r\/alpha$/)
    await page.goto('/nope/nothing-here')
    await page.getByRole('link', { name: 'Go home' }).click()
    await expect(page.getByTestId('repo-grid')).toBeVisible()
  })

  test('missing factory shows a not-found state', async ({ page }) => {
    await page.goto(rp('/f/does-not-exist-123'))
    await expect(page.getByTestId('editor-not-found')).toBeVisible()
  })
})
