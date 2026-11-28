import { test, expect } from "@mifal/smoke";

// Skills 4/5 (#140): Telegram skill sessions. The feature sits behind the toggle mifal-140-telegram-skills (the
// `telegram_skills` global setting); Telegram itself is not in the browser, so this checks the settings switch.
test("the Skills in Telegram switch is in Settings", async ({ page, toggle }) => {
  await page.goto("/settings");
  if (toggle && toggle.state === "off") {
    return;
  }
  await expect(page.getByTestId("settings-telegram-skills")).toBeVisible();
});
