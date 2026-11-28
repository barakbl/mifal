import { test, expect } from "@mifal/smoke";

// Follow-ups 3/3 (#157): a chat on the Follow-ups page with the built-in "Top 5 worth doing" skill.
// It sits behind the toggle mifal-157-followups-chat (the `followups_chat` global setting).
test("the Follow-ups chat shows only with the toggle on", async ({ page, toggle }) => {
  await page.goto("/follow-ups");
  const off = toggle && toggle.state === "off";
  const panel = page.getByTestId("followups-chat-panel");
  const ask = page.getByTestId("followups-chat-open"); // the mobile button
  // wait for the page to settle on its list or its empty state
  await expect(
    page.getByTestId("follow-ups-empty").or(page.getByTestId("follow-up")).or(page.getByTestId("follow-ups-grouped")).first(),
  ).toBeVisible();
  if (off) {
    await expect(panel).toBeHidden();
    await expect(ask).toBeHidden();
    return;
  }
  await expect(panel.or(ask).first()).toBeVisible();
});

test("the chat panel has a message box and answers a free question", async ({ page, toggle }) => {
  test.skip(!toggle || toggle.state === "off", "needs the toggle on");
  await page.goto("/follow-ups");
  const ask = page.getByTestId("followups-chat-open");
  if (await ask.isVisible()) await ask.click();
  const panel = page.getByTestId("followups-chat-panel");
  await expect(panel).toBeVisible();
  await expect(panel.getByTestId("chat-input")).toBeVisible();
  await expect(panel.getByTestId("chat-send")).toBeDisabled();
  await panel.getByTestId("chat-input").fill("What are the security ones about?");
  await panel.getByTestId("chat-send").click();
  await expect(panel.getByTestId("chat-assistant").first()).toBeVisible();
});
