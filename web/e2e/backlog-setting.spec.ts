import { test, expect } from '@playwright/test'
import { addFakeIssue, api, card, createWorkflow, deleteWorkflow, noHorizontalScroll, openEditor, ownIssue, setActive, wp } from './helpers'

// A fresh workflow claims nothing, so under `backlog: labeled` its Backlog is empty; the Details dialog's Backlog
// select turns on `all` and the board lists the open unclaimed issues (#75 is added by the spec and never claimed).
test.describe('Backlog setting in the Details dialog', () => {
  test.skip(({ isMobile }) => isMobile, 'desktop')

  test('changing Backlog to "Also open unclaimed issues" fills the board Backlog, and back empties it', async ({ page, request }, testInfo) => {
    test.setTimeout(90_000)
    const ISSUE = ownIssue(75, testInfo)
    addFakeIssue(ISSUE, 'Backlog setting issue')
    const id = await createWorkflow(request, 'template', 'backlog')
    try {
      await setActive(request, id, 1)
      await page.goto(wp(id))
      await expect(page.getByTestId('column-backlog')).toBeVisible()
      await expect(card(page, ISSUE)).toHaveCount(0)

      await openEditor(page, id)
      await page.setViewportSize({ width: 360, height: 780 })
      await page.getByTestId('workflow-details-button').click()
      await expect(page.getByTestId('details-dialog')).toBeVisible()
      await noHorizontalScroll(page)
      await expect(page.getByTestId('details-backlog')).toContainText('Only claimed tickets')
      await page.getByTestId('details-backlog').click()
      await page.getByRole('option', { name: 'Also open unclaimed issues' }).click()
      await page.getByTestId('details-save').click()
      await expect(page.getByTestId('details-dialog')).toHaveCount(0)
      const detail = await (await request.get(`${api()}/workflows/${id}`)).json()
      expect(detail.meta.backlog).toBe('all')

      await page.goto(wp(id))
      await expect(card(page, ISSUE)).toHaveAttribute('data-column', 'backlog', { timeout: 20_000 })

      await openEditor(page, id)
      await page.getByTestId('workflow-details-button').click()
      await expect(page.getByTestId('details-backlog')).toContainText('Also open unclaimed issues')
      await page.getByTestId('details-backlog').click()
      await page.getByRole('option', { name: 'Only claimed tickets' }).click()
      await page.getByTestId('details-save').click()
      await expect(page.getByTestId('details-dialog')).toHaveCount(0)
      await page.goto(wp(id))
      await expect(page.getByTestId('column-backlog')).toBeVisible()
      await expect(card(page, ISSUE)).toHaveCount(0)
    } finally {
      await deleteWorkflow(request, id)
    }
  })
})
