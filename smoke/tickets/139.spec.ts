import { test, expect } from "@mifal/smoke";

// Skills 3/5 (#139): skill buttons, the sticky banner and question cards in the web chats.
// The feature sits behind the toggle mifal-139-skill-buttons (the `skill_buttons` global setting).
test("skill buttons show in the New ticket chat only with the toggle on", async ({ page, toggle }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "New ticket" }).click();
  await page.getByTestId("ticket-title").fill("smoke: skill buttons");
  await page.getByTestId("ticket-chat-toggle").click();
  if (toggle && toggle.state === "off") {
    await expect(page.getByTestId("skill-banner")).toBeHidden();
    return;
  }
  await expect(page.getByTestId("skill-bar")).toBeVisible();
});

test("a skill shows its banner and End unloads it", async ({ page, toggle }) => {
  test.skip(!toggle || toggle.state === "off", "needs the toggle on");
  await page.goto("/");
  await page.getByRole("button", { name: "New ticket" }).click();
  await page.getByTestId("ticket-title").fill("smoke: skill banner");
  await page.getByTestId("ticket-chat-toggle").click();
  await page.getByTestId("skill-bar").getByRole("button").first().click();
  await expect(page.getByTestId("skill-banner")).toBeVisible();
  await page.getByTestId("skill-end").click();
  await expect(page.getByTestId("skill-banner")).toBeHidden();
});
