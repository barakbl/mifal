import { test, expect } from '@playwright/test'
import { uniqueName } from './helpers'

// Global workflow types (Settings → Workflow types).
test.describe('workflow types settings', () => {
  test.skip(({ isMobile }) => isMobile, 'desktop')

  test('built-ins are listed and cannot be deleted', async ({ page }) => {
    await page.goto('/settings')
    await expect(page.getByTestId('type-row-dev')).toBeVisible()
    await expect(page.getByTestId('type-row-input')).toBeVisible()
    await expect(page.getByTestId('type-row-dev').getByTestId('builtin-badge')).toBeVisible()
    await expect(page.getByTestId('type-delete-dev')).toHaveCount(0)
    await expect(page.getByTestId('type-edit-dev')).toBeVisible()
  })

  test('add, edit and delete a type', async ({ page }) => {
    const name = uniqueName('ty')
    const id = name.toLowerCase()
    await page.goto('/settings')
    await page.getByTestId('add-type').click()
    await page.getByTestId('type-form-name').fill(name)
    await page.getByTestId('type-icon-bug').click()
    await page.getByTestId('type-color-green').click()
    await page.getByTestId('type-save').click()
    const row = page.getByTestId(`type-row-${id}`)
    await expect(row).toBeVisible()
    await expect(row).toContainText(name)

    await page.getByTestId(`type-edit-${id}`).click()
    await page.getByTestId('type-form-name').fill(`${name} renamed`)
    await page.getByTestId('type-icon-shield').click()
    await page.getByTestId('type-save').click()
    await expect(row).toContainText(`${name} renamed`)
    const types = (await (await page.request.get('/api/workflow-types')).json()) as { id: string; icon: string; color: string; name: string }[]
    expect(types.find((t) => t.id === id)).toMatchObject({ icon: 'shield', color: 'green', name: `${name} renamed` })

    await page.getByTestId(`type-delete-${id}`).click()
    await page.getByTestId('type-delete-confirm').click()
    await expect(row).toHaveCount(0)
  })

  test('deleting a type that a workflow uses lists where it is used', async ({ page }) => {
    await page.goto('/settings')
    await page.getByTestId('type-delete-security').click()
    await page.getByTestId('type-delete-confirm').click()
    const used = page.getByTestId('type-in-use')
    await expect(used).toBeVisible()
    await expect(used).toContainText('alpha')
    await expect(used).toContainText('security')
    await expect(page.getByTestId('type-row-security')).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(page.getByTestId('type-row-security')).toBeVisible()
  })
})
