// Feature design 8/8: the studio, end to end with the fake agent and the fake GitHub. One happy path: an approved brief,
// two options built, switching option and version, a request for a change, a chat suggestion, "Apply changes" (it sends the
// approved changes only), a review whose findings join the one changes list and are all decided, then "Finish design" into a docs PR and a ticket. The second half runs at 360 px (the viewport is
// resized in the same test, so one issue and one workflow serve both): no sideways scroll, 44 px touch targets, the
// "no compare on a phone" note and the overflow menu. Issue 60 belongs to this spec.
import { expect, test, type Page } from '@playwright/test'
import { addFakeIssue, api, createWorkflow, noHorizontalScroll, rp, setActive } from './helpers'

const ISSUE = 60
const BRIEF = '# Gadget list\n<!-- has-ui: true -->\n\n## Goals\n- Find a gadget fast\n\n## Screens\n- **Main screen**: the list\n  - Empty\n  - Error\n\n## Constraints\n- Works on mobile\n\n## Open questions\n- Who may edit a gadget?\n'

test.describe('design studio', () => {
  test.skip(({ isMobile }) => isMobile, 'one run on the desktop project; it resizes to 360 px itself')

  test('brief → options → versions → pin → chat → review → finish, then the phone checks', async ({ page, request }) => {
    test.setTimeout(240_000)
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
    await expect(page.getByTestId('pin-mode')).toBeVisible()

    // a change requested on the demo (it starts approved), a chat suggestion (it starts proposed: approve it), then apply both into version 2
    await page.getByTestId('pin-mode').click()
    await page.frameLocator('[data-testid=demo-frame]').locator('body').click({ position: { x: 40, y: 40 } })
    const draft = page.getByTestId('pin-draft')
    await expect(draft).toBeVisible()
    await page.getByTestId('pin-draft-text').fill('Make this heading bigger')
    await page.getByTestId('pin-draft-save').click()
    await expect(page.getByTestId('changes-panel')).toContainText('Make this heading bigger')
    await page.getByTestId('chat-input').fill('Also tighten the spacing')
    await page.getByTestId('chat-send').click()
    await expect(page.getByTestId('chat-panel')).toContainText('Also tighten the spacing')
    const suggestion = page.getByTestId('changes-panel').locator('li', { hasText: 'Also tighten the spacing' })
    await expect(suggestion).toContainText('To decide')
    await expect(page.getByTestId('apply-changes')).toContainText('1 approved') // the suggestion is not sent until it is approved
    await suggestion.getByRole('button', { name: 'Approve' }).click()
    await expect(page.getByTestId('apply-changes')).toContainText('2 approved')
    await expect(page.getByTestId('apply-changes')).toBeEnabled()
    await page.getByTestId('apply-changes').click()
    await expect(page.getByTestId('version-select').locator('option')).toHaveCount(2, { timeout: 90_000 })
    await expect(page.getByTestId('version-select')).toHaveValue('v2')
    await page.getByTestId('version-select').selectOption('v1')
    await expect(page.getByTestId('restore-version')).toBeVisible()
    await page.getByTestId('version-select').selectOption('v2')

    // review: its findings join the changes list, and every one is decided there (no separate review panel)
    await page.getByTestId('start-review').click()
    await expect(page.getByTestId('review-round')).toContainText('new', { timeout: 120_000 })
    await expect(page.getByTestId('review-running')).toBeHidden()
    let n = 0
    while ((await page.locator('[data-testid^="approve-"]').count()) > 0) {
      const approve = page.locator('[data-testid^="approve-"]').first()
      const id = (await approve.getAttribute('data-testid'))!.replace('approve-', '')
      // Approving would need "Apply changes" and a new review before the gate opens; rejecting every finding opens it
      n++
      await page.getByTestId(`reject-${id}`).click()
      await page.getByTestId(`reject-reason-${id}`).fill('Not needed for this feature')
      await page.getByTestId(`reject-confirm-${id}`).click()
      await expect(page.getByTestId(`pin-status-${id}`)).toContainText('Rejected')
    }
    expect(n).toBeGreaterThan(0)

    // approve the screen (#612): the dialog shows every state's thumbnails first; an approved screen is frozen, and no
    // fresh review is needed for the gate afterwards
    await expect(page.getByTestId('screens-list')).toBeVisible()
    const row = page.getByTestId('screen-row').first()
    await expect(row).toHaveAttribute('data-status', /not reviewed|has open items/)
    await row.getByTestId('screen-approve').click()
    const approveDialog = page.getByTestId('approve-dialog')
    await expect(approveDialog.getByTestId('approve-state')).toHaveCount(2) // Empty and Error
    await expect(approveDialog.getByRole('img')).toHaveCount(4) // each at 360 px and desktop
    await approveDialog.getByTestId('approve-confirm').click()
    await expect(row).toHaveAttribute('data-status', 'approved', { timeout: 30_000 })
    await expect(page.getByTestId('screens-count')).toContainText('1 of 1 approved')
    await expect(row.getByTestId('screen-reopen')).toBeVisible()

    // the phone half, on the same page
    await page.setViewportSize({ width: 360, height: 740 })
    await page.getByTestId('view-demo').click()
    await expect(page.getByTestId('budget-chip')).toBeVisible()
    await expect(page.getByTestId('no-compare-note')).toBeVisible()
    await expect(page.getByTestId('compare-toggle')).toBeHidden()
    expect(await noHorizontalScroll(page)).toBe(true)
    await expectTouchSized(page, ['more-actions', 'view-demo', 'view-shots', 'version-select', 'pin-mode', 'apply-changes', 'chat-send'])
    await page.getByTestId('more-actions').click()
    await expect(page.getByTestId('close-design-menu')).toBeVisible()
    await expect(page.getByTestId('raise-budget-menu')).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(page.getByTestId('close-design-menu')).toBeHidden()

    // the brief's open question blocks Finish until it is answered (or left to the coder)
    await expect(page.getByTestId('open-questions')).toBeVisible()
    await expect(page.getByTestId('finish-design')).toBeDisabled()
    await expect(page.getByTestId('finish-blockers')).toContainText('open question', { timeout: 30_000 })
    await expectTouchSized(page, ['question-answer-0', 'question-coder-label-0', 'question-save-0'])
    await page.getByTestId('question-coder-0').check()
    await page.getByTestId('question-constraint-0').fill('Only the owner edits')
    await page.getByTestId('question-save-0').click()
    await expect(page.getByTestId('question-done-0')).toBeVisible()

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
