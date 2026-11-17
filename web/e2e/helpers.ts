import { expect, type APIRequestContext, type Page } from '@playwright/test'

let counter = 0
export function uniqueName(prefix = 'e2e') {
  counter += 1
  return `${prefix}-${Date.now().toString(36)}-${counter}-${Math.random().toString(36).slice(2, 6)}`
}

/** Create a factory through the API. `template` copies the seeded default. */
export async function createFactory(
  request: APIRequestContext,
  source: 'empty' | 'template' = 'template',
  prefix = 'e2e',
) {
  const name = uniqueName(prefix)
  const res = await request.post('/api/factories', { data: { name, source } })
  expect(res.status(), await res.text()).toBe(201)
  return name
}

export async function deleteFactory(request: APIRequestContext, name: string) {
  await request.delete(`/api/factories/${name}`)
}

export async function openEditor(page: Page, name: string) {
  await page.goto(`/f/${name}`)
  await expect(page.getByTestId('editor-canvas')).toBeVisible()
}

export function nodes(page: Page) {
  return page.locator('[data-testid^="node-"]')
}

export async function nodeCount(page: Page) {
  return nodes(page).count()
}

/** Wait until the canvas shows exactly `n` nodes. */
export async function expectNodeCount(page: Page, n: number) {
  await expect(nodes(page)).toHaveCount(n)
}

export async function noHorizontalScroll(page: Page) {
  return page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)
}
