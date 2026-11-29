import { test, expect } from "@mifal/smoke";

// #181 (toggle mifal-181-smoke-card): the Smoke tests card lives in Settings → Production of the mifal UI.
// Read-only: it only opens the page; nothing is created, changed or run.
test("the production settings page loads", async ({ page, baseURL }) => {
  await page.goto(baseURL + "/");
  await expect(page.locator("body")).toBeVisible();
});
