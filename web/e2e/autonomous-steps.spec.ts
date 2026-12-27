import { test, expect, type Page } from '@playwright/test'
import { createWorkflow, deleteWorkflow, noHorizontalScroll, openEditor } from './helpers'

// #1526: the field "In autonomous umbrellas" and the "At the gate" label of a step, on a phone and a desktop, in dark and
// in light. The toggle is turned on for this page only (not globally), so parallel specs are not touched.

const TOGGLE = 'mifal-1522-autonomous-umbrella'
const features = (state: 'on' | 'off') => ({
  toggles: [{ name: TOGGLE, description: '', state, ticket: null, pr: null, created_at: '2026-12-27T00:00:00Z', changed_at: '2026-12-27T00:00:00Z', changed_by: 'owner', declared: true, cleanup: false }],
  new: [],
})

async function open(page: Page, request: Parameters<typeof createWorkflow>[0], state: 'on' | 'off', theme: 'dark' | 'light') {
  await page.route('**/api/features', (route) => route.fulfill({ json: features(state) }))
  await page.emulateMedia({ colorScheme: theme })
  const id = await createWorkflow(request, 'template')
  await openEditor(page, id)
  await expect(page.locator('html')).toHaveClass(theme === 'dark' ? /dark/ : /^(?!.*dark)/)
  return id
}

async function select(page: Page, testId: string, isMobile: boolean) {
  const node = page.getByTestId(testId)
  // on a phone the canvas is not fitted: the cards overlap the edges, so a tap lands on something else; the card gets the click
  await (isMobile ? node.dispatchEvent('click') : node.click())
  await expect(page.getByTestId('inspector')).toBeVisible()
}

for (const theme of ['dark', 'light'] as const) {
  test.describe(`autonomous steps (${theme})`, () => {
    test('the UI review waits for the gate; changing the field moves it into each ticket and back', async ({ page, request, isMobile }) => {
      const id = await open(page, request, 'on', theme)
      const ui = page.getByTestId('node-n_rev_ui')
      const pill = ui.getByTestId('at-the-gate')
      await expect(pill).toBeVisible()
      await expect(pill).toHaveText('At the gate')
      // the Code review runs in each ticket: no label
      await expect(page.getByTestId('node-n_rev_code').getByTestId('at-the-gate')).toHaveCount(0)

      await select(page, 'node-n_rev_ui', isMobile)
      const field = page.getByTestId('inspector-in-autonomous')
      await expect(field).toBeVisible()
      await expect(field).toHaveText(/Default \(at the gate\)/)
      expect(await noHorizontalScroll(page)).toBe(true)
      const box = (await field.boundingBox())!
      expect(box.height).toBeGreaterThanOrEqual(isMobile ? 40 : 30)

      await (isMobile ? field.tap() : field.click())
      const option = page.getByRole('option', { name: 'In each ticket' })
      await (isMobile ? option.tap() : option.click())
      await expect(field).toHaveText(/In each ticket/)
      await expect(pill).toHaveCount(0)

      await (isMobile ? field.tap() : field.click())
      const gate = page.getByRole('option', { name: 'At the gate', exact: true })
      await (isMobile ? gate.tap() : gate.click())
      await expect(pill).toBeVisible()
      await deleteWorkflow(request, id)
    })

    test('a check has the field too, and the CI step waits for the gate by default', async ({ page, request, isMobile }) => {
      const id = await open(page, request, 'on', theme)
      await select(page, 'node-n_tests', isMobile)
      await expect(page.getByTestId('inspector-in-autonomous')).toHaveText(/Default \(in each ticket\)/)
      await expect(page.getByTestId('node-n_tests').getByTestId('at-the-gate')).toHaveCount(0)
      await expect(page.getByTestId('node-n_contract').getByTestId('at-the-gate')).toBeVisible()
      await deleteWorkflow(request, id)
    })

    test('a Coder has no field', async ({ page, request, isMobile }) => {
      const id = await open(page, request, 'on', theme)
      await select(page, 'node-n_code', isMobile)
      await expect(page.getByTestId('inspector-agent-select')).toBeVisible()
      await expect(page.getByTestId('inspector-in-autonomous')).toHaveCount(0)
      await deleteWorkflow(request, id)
    })

    test('with the toggle off the field and the label are hidden', async ({ page, request, isMobile }) => {
      const featuresRead = page.waitForResponse('**/api/features')
      const id = await open(page, request, 'off', theme)
      await featuresRead
      await expect(page.getByTestId('node-n_rev_ui')).toBeVisible()
      await expect(page.getByTestId('at-the-gate')).toHaveCount(0)
      await select(page, 'node-n_rev_ui', isMobile)
      await expect(page.getByTestId('inspector-run-on')).toBeVisible()
      await expect(page.getByTestId('inspector-in-autonomous')).toHaveCount(0)
      await deleteWorkflow(request, id)
    })
  })
}
