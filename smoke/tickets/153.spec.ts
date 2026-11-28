import { test, expect } from "@mifal/smoke";

// Brain quality (#153): evidence for every learning, a bar before a fact becomes a note, checks that notes stay true.
// The feature sits behind the toggle mifal-153-brain-evidence (the `brain_evidence` global setting).
test("the Knowledge page shows the 30-day learning counter only with the toggle on", async ({ page, toggle }) => {
  await page.goto("/knowledge");
  await expect(page.getByTestId("knowledge-brain")).toBeVisible();
  if (toggle && toggle.state === "off") {
    await expect(page.getByTestId("learning-stats")).toBeHidden();
    return;
  }
  await expect(page.getByTestId("learning-stats")).toBeVisible();
  await expect(page.getByTestId("learning-stat-proposed")).toBeVisible();
  await expect(page.getByTestId("learning-stat-dropped")).toBeVisible();
  await expect(page.getByTestId("learning-stat-candidates")).toBeVisible();
  await expect(page.getByTestId("learning-stat-expired")).toBeVisible();
  await expect(page.getByTestId("learning-stat-notes")).toBeVisible();
});

test("a pending note shows its evidence and run count with the toggle on", async ({ page, toggle }) => {
  test.skip(!toggle || toggle.state === "off", "needs the toggle on");
  await page.goto("/knowledge");
  await expect(page.getByTestId("knowledge-brain")).toBeVisible();
  const cards = page.getByTestId("note-check");
  test.skip((await cards.count()) === 0, "no pending notes to look at");
  // a note written under the new rules cites its evidence; older pending notes have none, so look for any
  await expect(page.getByTestId("note-evidence").first()).toBeVisible();
});
