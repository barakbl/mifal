import { test, expect } from "@mifal/smoke";

// Stacked umbrellas 1/3 (#167): umbrella issues get a Tracking state on the board.
// It sits behind the toggle mifal-167-umbrellas (the `umbrellas` global setting).
test("the board shows umbrella badges only with the toggle on", async ({ page, toggle }) => {
  await page.goto("/");
  const off = toggle && toggle.state === "off";
  // the board has loaded once a column heading is visible
  await expect(page.getByRole("heading", { name: /backlog/i }).first()).toBeVisible();
  const badges = page.locator('[data-testid^="umbrella-"]');
  if (off) {
    await expect(badges).toHaveCount(0);
    return;
  }
  // with it on, a repo without umbrellas shows no badge, one with umbrellas shows "Umbrella" or "Tracking n/m"
  const count = await badges.count();
  for (let i = 0; i < count; i++) {
    await expect(badges.nth(i)).toHaveText(/Umbrella|Tracking \d+\/\d+/);
  }
});
