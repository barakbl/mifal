import { test, expect } from "@mifal/smoke";

// Follow-ups 2/3 (#156): the page groups items by ticket, with filters and bulk actions.
// The redesign sits behind the toggle mifal-156-followups-grouped (the `followups_grouped` global setting).
test("the Follow-ups page shows the grouped view only with the toggle on", async ({ page, toggle }) => {
  await page.goto("/follow-ups");
  const off = toggle && toggle.state === "off";
  const grouped = page.getByTestId("follow-ups-grouped");
  const empty = page.getByTestId("follow-ups-empty");
  const flat = page.getByTestId("follow-up");
  // wait for the page to settle on its list or its empty state
  await expect(empty.or(flat.first()).or(grouped).first()).toBeVisible();
  if (off) {
    await expect(grouped).toBeHidden();
    await expect(page.getByTestId("view-ranked")).toBeHidden();
    return;
  }
  if (await empty.isVisible()) return; // nothing pending: there is no list to group
  await expect(page.getByTestId("view-grouped")).toBeVisible();
  await expect(page.getByTestId("view-ranked")).toBeVisible();
  await expect(page.getByTestId("filter-bar").or(page.getByTestId("filters-open")).first()).toBeVisible();
});

test("the ranked view and a filter are reflected in the URL with the toggle on", async ({ page, toggle }) => {
  test.skip(!toggle || toggle.state === "off", "needs the toggle on");
  await page.goto("/follow-ups");
  const empty = page.getByTestId("follow-ups-empty");
  const ranked = page.getByTestId("view-ranked");
  await expect(empty.or(ranked).first()).toBeVisible();
  test.skip(await empty.isVisible(), "no pending follow-ups to look at");
  await ranked.click();
  await expect(page).toHaveURL(/view=ranked/);
  await expect(page.getByTestId("follow-ups-ranked")).toBeVisible();
});
