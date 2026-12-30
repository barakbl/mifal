// Feature design 8/8: the studio, end to end with the fake agent and the fake GitHub. One happy path: an approved brief,
// two options built, switching option and version, a change applied from the focus view (design-focus.spec.ts covers that view), a review whose findings join the one changes list and are all decided, then "Finish design" into a docs PR and a ticket. The second half runs at 360 px (the viewport is
// resized in the same test, so one issue and one workflow serve both): no sideways scroll, 44 px touch targets, the
// "no compare on a phone" note and the overflow menu. Issue 60 belongs to this spec.
import { expect, test, type Page } from '@playwright/test'
import { addFakeIssue, api, createWorkflow, noHorizontalScroll, ownIssue, rp, setActive } from './helpers'

const BASE_ISSUE = 60 // a retry uses 1060 (see ownIssue)
const BRIEF = '# Gadget list\n<!-- has-ui: true -->\n\n## Goals\n- Find a gadget fast\n\n## Screens\n- **Main screen**: the list\n  - Empty\n  - Error\n\n## Constraints\n- Works on mobile\n\n## Open questions\n- Who may edit a gadget?\n'

test.describe('design studio', () => {
  test.skip(({ isMobile }) => isMobile, 'one run on the desktop project; it resizes to 360 px itself')

  test('brief → options → versions → pin → chat → review → finish, then the phone checks', async ({ page, request }, testInfo) => {
    test.setTimeout(240_000)
    const ISSUE = ownIssue(BASE_ISSUE, testInfo)
    addFakeIssue(ISSUE, 'Design the gadget list', ['enhancement'])
    const wf = await createWorkflow(request, 'template', 'design', 'alpha', 'design')
    await setActive(request, wf, 1)

    // the issue is picked up on the next sync; move it into the design workflow and wait until the run parks at the studio
    await expect.poll(async () => (await request.post(`${api()}/issues/${ISSUE}/move`, { data: { to: 'ready', workflow: wf } })).status(), { timeout: 30_000 }).toBeLessThan(300)
    await expect.poll(async () => {
      const res = await request.get(`${api()}/issues/${ISSUE}/design`)
      return res.ok() ? ((await res.json()) as { status: string }).status : res.status()
    }, { timeout: 60_000 }).toBe('waiting')
    const approved = await request.post(`${api()}/issues/${ISSUE}/design/brief/approve`, { data: { markdown: BRIEF, has_ui: true } })
    expect(approved.status(), await approved.text()).toBeLessThan(300)

    await page.goto(rp(`/design/${ISSUE}`))
    await expect(page.getByTestId('design-title')).toContainText(`#${ISSUE}`)
    await expect(page.getByTestId('budget-text')).toContainText('of $')

    // two options
    await page.getByTestId('count-2').click()
    await page.getByTestId('propose-directions').click()
    await expect(page.getByLabel('Option 1 name')).not.toHaveValue('')
    await page.getByTestId('build-options').click()
    await expect(page.getByTestId('tab-a')).toBeVisible({ timeout: 30_000 })
    await expect(page.getByTestId('demo-frame')).toBeVisible({ timeout: 90_000 })
    await expect(page.getByTestId('design-working')).toHaveCount(0, { timeout: 90_000 })

    // switch option, pick one, switch back (the arrow keys move between the tabs)
    await page.getByTestId('tab-a').focus()
    await page.keyboard.press('ArrowRight')
    await expect(page.getByTestId('tab-b')).toHaveAttribute('aria-selected', 'true')
    await page.getByTestId('tab-a').click()
    const pick = page.getByTestId('pick-a')
    if (await pick.isVisible()) await pick.click()
    await expect(page.getByTestId('open-focus')).toBeVisible()
    await expect(page.getByTestId('pin-mode')).toHaveCount(0) // changes are requested in the focus view (design-focus.spec.ts)

    // a change that is already approved (the focus view's Request change makes the same item), applied into version 2 from the focus view
    const pin = await request.post(`${api()}/issues/${ISSUE}/design/options/a/versions/v1/pins`, { data: { selector: 'body', text: 'Make this heading bigger' } })
    expect(pin.status(), await pin.text()).toBe(201)
    await page.goto(rp(`/design/${ISSUE}/view?option=a&version=v1`))
    await page.getByTestId('panel-tab-changes').click()
    await expect(page.getByTestId('apply-changes')).toContainText('1 approved')
    await expect(page.getByTestId('apply-changes')).toBeEnabled()
    await page.getByTestId('apply-changes').click()
    await expect(page.getByTestId('focus-version').locator('option')).toHaveCount(2, { timeout: 90_000 })
    await expect(page.getByTestId('focus-version')).toHaveValue('v2')
    await page.goto(rp(`/design/${ISSUE}?step=refine`))
    await expect(page.getByTestId('changes-panel')).toContainText('Make this heading bigger')
    await expect(page.getByTestId('version-select').locator('option')).toHaveCount(2, { timeout: 90_000 })
    await expect(page.getByTestId('version-select')).toHaveValue('v2')
    await page.getByTestId('version-select').selectOption('v1')
    await expect(page.getByTestId('versions-card').getByTestId('restore-v1')).toBeVisible() // an older version offers Restore in the versions card
    await page.getByTestId('version-select').selectOption('v2')

    // review: its findings join the changes list, and every one is decided there (no separate review panel)
    await page.getByTestId('start-review').click()
    await expect(page.getByTestId('review-round')).toContainText('new', { timeout: 120_000 })
    await expect(page.getByTestId('review-running')).toBeHidden()
    let n = 0
    const changes = page.getByTestId('changes-panel')
    // count() does not wait: the findings are drawn a moment after the review ends
    await expect(changes.locator('[data-testid^="approve-"]').first()).toBeVisible()
    while ((await changes.locator('[data-testid^="approve-"]').count()) > 0) {
      const approve = changes.locator('[data-testid^="approve-"]').first()
      const id = (await approve.getAttribute('data-testid'))!.replace('approve-', '')
      // Approving would need "Apply changes" and a new review before the gate opens; rejecting every finding opens it
      n++
      await page.getByTestId(`reject-${id}`).click()
      await page.getByTestId(`reject-reason-${id}`).fill('Not needed for this feature')
      await page.getByTestId(`reject-confirm-${id}`).click()
      await expect(page.getByTestId(`pin-status-${id}`)).toContainText('Rejected')
    }
    expect(n).toBeGreaterThan(0)

    // approve the screen on the Approve step: an approved screen is frozen, and no fresh review is needed for the gate afterwards
    await page.goto(rp(`/design/${ISSUE}?step=approve`))
    await expect(page.getByTestId('approve-grid')).toBeVisible()
    const row = page.getByTestId('approve-card').first()
    await expect(row.getByTestId('card-name')).toContainText('Main screen')
    await row.getByTestId('card-approve').click()
    await expect(row).toHaveAttribute('data-kind', 'approved', { timeout: 30_000 })
    await expect(page.getByTestId('approve-count')).toContainText('1 of 1 screens approved')
    await expect(row.getByTestId('card-reopen')).toBeVisible()

    // the phone half: the Refine step at 360 px
    await page.setViewportSize({ width: 360, height: 740 })
    await page.goto(rp(`/design/${ISSUE}?step=refine`))
    await expect(page.getByTestId('budget-chip')).toBeVisible()
    await expect(page.getByTestId('no-compare-note')).toBeVisible()
    await expect(page.getByTestId('compare-toggle')).toBeHidden()
    expect(await noHorizontalScroll(page)).toBe(true)
    await expectTouchSized(page, ['more-actions', 'version-select', 'open-focus'])
    await page.getByTestId('more-actions').click()
    await expect(page.getByTestId('close-design-menu')).toBeVisible()
    await expect(page.getByTestId('raise-budget-menu')).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(page.getByTestId('close-design-menu')).toBeHidden()

    // the brief's open question blocks Finish until it is answered (or left to the designer): answered on the Brief step
    await page.goto(rp(`/design/${ISSUE}?step=brief`))
    await expect(page.getByTestId('open-questions')).toBeVisible()
    await expect(page.getByTestId('finish-design')).toBeEnabled() // never greyed out: its popup lists what is missing
    await expectTouchSized(page, ['question-answer-0', 'question-designer-0', 'question-coder-0', 'question-save-0'])
    await page.getByTestId('question-designer-0').click() // "the designer decides" saves at once
    await expect(page.getByTestId('question-0')).toHaveAttribute('data-mode', 'pending')
    await page.getByTestId('question-constraint-0').fill('Only the owner edits')
    await page.getByTestId('question-constraint-save-0').click()
    await expect(page.getByTestId('question-constraint-save-0')).toBeDisabled() // saved: the field equals the stored constraint
    // the demo is built, so a question the designer left open waits for the owner: answer it, then Finish opens
    await expect(async () => { // the row is drawn again when the constraint comes back, which empties the field: type again
      await page.getByTestId('question-answer-0').fill('Only the owner edits it')
      await page.getByTestId('question-save-0').click({ timeout: 2000 })
      await expect(page.getByTestId('question-0')).toHaveAttribute('data-mode', 'answered', { timeout: 2000 })
    }).toPass()

    // finish at 360 px: the footer is pinned, then the docs PR and the ticket
    await expect(page.getByTestId('finish-design')).toBeEnabled({ timeout: 30_000 })
    await page.getByTestId('finish-design').click()
    const dialog = page.getByTestId('finish-dialog')
    await expect(dialog.getByTestId('finish-create')).toBeVisible({ timeout: 60_000 })
    expect(await noHorizontalScroll(page)).toBe(true)
    await expectTouchSized(page, ['finish-create'])
    await expect(dialog.getByTestId('split-requirements')).toBeVisible() // every item of the brief has an id and one owner
    await expect(dialog.getByTestId('requirements-problems')).toBeHidden()
    await dialog.getByTestId('finish-create').click()
    await expect(dialog.getByTestId('finish-result')).toContainText('The design is finished', { timeout: 60_000 })
    await dialog.getByTestId('finish-done').click()
  })
})

/** Every named control is at least 44 px high (and inside the viewport width). Polled: a dialog zooms in while it opens. */
async function expectTouchSized(page: Page, ids: string[]) {
  for (const id of ids) {
    const target = page.getByTestId(id).first()
    await expect.poll(async () => (await target.boundingBox())?.height ?? 0, { message: `${id} height`, timeout: 5_000 }).toBeGreaterThanOrEqual(43.5)
    const box = (await target.boundingBox())!
    expect(box.x + box.width, id).toBeLessThanOrEqual(361)
  }
}
