import { expect, type Page } from '@playwright/test'

/** The Add repo surface: the form on a phone, the column workspace on desktop (#1056, design 1014). */
export const addRepoSurface = (page: Page) => page.getByTestId('add-repo-form').or(page.getByTestId('add-repo-workspace'))

export const isDesktopView = (page: Page) => (page.viewportSize()?.width ?? 1280) >= 768

/**
 * Shows the folder `display` (a `~/…` path) in the open Add repo surface: typed into the address bar on desktop,
 * typed into the form and Browse… on a phone. Resolves when the folder's verdict is up (the listing has loaded by then, so
 * a later `typePath` is not overwritten by it).
 */
export async function browseTo(page: Page, display: string) {
  const path = page.getByTestId('add-repo-path')
  await path.fill(display)
  if (isDesktopView(page)) await path.press('Enter')
  else await page.getByTestId('add-repo-browse').click()
  await expect(page.getByTestId('folder-verdict')).toBeVisible()
  await expect(page.getByTestId('verdict-loading')).toHaveCount(0)
}
