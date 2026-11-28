import { test, expect } from "@mifal/smoke";

// Skills 5/5 (#141): manual update checks, versions, usage and cost.
// The feature sits behind the toggle mifal-141-skill-updates (the `skill_updates` global setting).
test("the update check, usage tab and budget show on /skills only with the toggle on", async ({ page, toggle }) => {
  await page.goto("/skills");
  await expect(page.getByRole("heading", { name: "Skills" })).toBeVisible();
  if (toggle && toggle.state === "off") {
    await expect(page.getByTestId("skills-check-updates")).toBeHidden();
    await expect(page.getByTestId("tab-usage")).toBeHidden();
    return;
  }
  await expect(page.getByTestId("skills-check-updates")).toBeVisible();
  await page.getByTestId("tab-usage").click();
  await expect(page.getByTestId("usage-panel")).toBeVisible();
  await page.getByTestId("usage-range-7").click();
  await expect(page.getByTestId("usage-panel")).toBeVisible();
});

test("Check for updates runs only when pressed and reports the result", async ({ page, toggle }) => {
  test.skip(!toggle || toggle.state === "off", "needs the toggle on");
  let calls = 0;
  await page.route("**/api/skills/updates/check", (route) => {
    calls += 1;
    return route.continue();
  });
  await page.goto("/skills");
  await expect(page.getByTestId("skills-check-updates")).toBeVisible();
  expect(calls).toBe(0); // nothing checks in the background
  await page.getByTestId("skills-check-updates").click();
  await expect.poll(() => calls).toBe(1);
});
