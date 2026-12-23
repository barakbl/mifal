// The challenge detail, the rulings and "Challenge this" (#1202, docs/challenger.md). The APIs are stubbed per state so each
// state is exact. Screenshots (360 and desktop, light and dark) go to $MIFAL_SPEC_SHOTS_DIR through spec-shots.ts.
import { expect, test, type Page, type Route } from '@playwright/test'
import { APPLIED_DETAIL, check, detail, DRAFT_DETAIL, FC_ERROR, FC_FLIPPED, FC_HOLDS, NOTE_DONE_DETAIL, RAISED_AGAIN_CARD, REVIEW_DETAIL, RULING, RULINGS, SETTING_DETAIL, TESTING_DETAIL, UNDONE_DETAIL } from '../src/features/challenger/detailFixtures'
import { BUDGET_UNDER } from '../src/features/challenger/fixtures'
import type { ChallengeDetail, FactCheckDetail, Ruling } from '../src/lib/api/types'
import { rp } from './helpers'
import { shoot } from './spec-shots'

interface State {
  card: ChallengeDetail
  fc: FactCheckDetail | null
  rulings: Ruling[]
  owner: ChallengeDetail[]
  fail: Record<string, { status: number; detail: string }>
}

async function stub(page: Page, s: Partial<State> = {}) {
  await page.unrouteAll({ behavior: 'ignoreErrors' })
  const st: State = { card: DRAFT_DETAIL, fc: FC_HOLDS, rulings: RULINGS, owner: [], fail: {}, ...s }
  const json = (route: Route, body: unknown) => route.fulfill({ json: body })
  await page.route('**/api/repos/alpha/fact-checks/**', (route) => json(route, st.fc))
  await page.route('**/api/repos/alpha/runs', (route) => json(route, [{ ticket: '12', seq: 1, kind: 'issue', status: 'succeeded', finished_at: '2026-12-19T10:00:00Z' }]))
  await page.route('**/api/repos/alpha/issues', (route) => (st.fail.issue ? route.fulfill({ status: st.fail.issue.status, json: { detail: st.fail.issue.detail } }) : json(route, { number: 1301, url: '', started: false, workflow: null })))
  await page.route('**/api/repos/alpha/challenges**', (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname.replace('/api/repos/alpha/challenges', '')
    const fail = Object.entries(st.fail).find(([k]) => path.endsWith(`/${k}`))
    if (fail) return route.fulfill({ status: fail[1].status, json: { detail: fail[1].detail } })
    if (path === '/budget') return json(route, BUDGET_UNDER)
    if (path === '/last-look') return json(route, null)
    if (path === '/dropped') return json(route, { dropped: 0 })
    if (path === '/rulings') return json(route, st.rulings)
    if (path === '/look') return json(route, { outcome: 'card', challenge_id: 150, reason: '' })
    if (path.endsWith('/ticket')) return json(route, st.card)
    if (/^\/\d+$/.test(path)) return json(route, st.card)
    return json(route, url.searchParams.get('target') === 'owner' ? st.owner : [st.card])
  })
}

const open = (page: Page, id: number) => page.goto(rp(`/challenger/${id}`))
const visible = (page: Page, testId: string) => async () => { await expect(page.getByTestId(testId).first()).toBeVisible() }

test.describe.configure({ mode: 'serial' })

test.describe('Challenge detail', () => {
  test('R14 fact check holds, flipped, error and running', async ({ page }) => {
    const cases: [string, FactCheckDetail | null, ChallengeDetail, string][] = [
      ['holds', FC_HOLDS, REVIEW_DETAIL, 'holds'], ['flipped', FC_FLIPPED, REVIEW_DETAIL, 'flipped'],
      ['error', FC_ERROR, REVIEW_DETAIL, 'error'], ['running', check(null), TESTING_DETAIL, 'running'],
    ]
    for (const [name, fc, card, state] of cases) {
      await stub(page, { card, fc })
      await open(page, card.id)
      await shoot(page, 'R14', 'challenge-detail', `fact-check-${name}`, async () => {
        await expect(page.getByTestId('fact-check')).toHaveAttribute('data-state', state)
      })
    }
  })

  test('R15 the ticket draft is read in full and created with one click', async ({ page }) => {
    await stub(page)
    await open(page, 145)
    await shoot(page, 'R15', 'challenge-detail', 'ticket-draft-read-in-full', async () => {
      await expect(page.getByTestId('ticket-draft')).toContainText('Done when the plan of a web ticket names a type file')
    })
    await expect(page.getByTestId('accept')).toHaveText('Create ticket')
    await expect(page.getByTestId('accept')).toBeDisabled() // a long draft is read in full first
    await page.getByTestId('ticket-read-full').click()
    let release: () => void = () => undefined
    const gate = new Promise<void>((r) => { release = r })
    await page.route('**/api/repos/alpha/issues', async (route) => { await gate; await route.fulfill({ json: { number: 1301, url: '', started: false, workflow: null } }).catch(() => undefined) })
    await page.getByTestId('accept').click()
    await shoot(page, 'R15', 'challenge-detail', 'created-with-progress', async () => {
      await expect(page.getByTestId('ticket-progress')).toBeVisible()
    })
    release()
    await stub(page, { card: { ...DRAFT_DETAIL, state: 'applied', linked_ticket: 1301 } })
    await open(page, 145)
    await shoot(page, 'R15', 'challenge-detail', 'ticket-created', visible(page, 'linked-ticket'))
  })

  test('R16 an empty dismiss reason is refused', async ({ page }) => {
    await stub(page, { card: SETTING_DETAIL })
    await open(page, 141)
    await page.getByTestId('dismiss-open').click()
    await page.getByTestId('dismiss-submit').click()
    await shoot(page, 'R16', 'challenge-detail', 'empty-dismiss-reason-refused', async () => {
      await expect(page.getByTestId('dismiss-error')).toContainText('a dismissal needs a reason')
    })
  })

  test('R17 undone', async ({ page }) => {
    await stub(page, { card: UNDONE_DETAIL })
    await open(page, 139)
    await shoot(page, 'R17', 'challenge-detail', 'undone', visible(page, 'undone'))
  })

  test('R18 applied: expected effect, deadline, standing, end result', async ({ page }) => {
    await stub(page, { card: APPLIED_DETAIL, fc: null })
    await open(page, 137)
    await shoot(page, 'R18', 'challenge-detail', 'applied-expected-effect-deadline-standing-end-result', async () => {
      await expect(page.getByTestId('follow-through')).toContainText('Deadline')
    })
  })

  test('R19 phone: the drawer is a full-screen sheet and the actions are its footer', async ({ page }) => {
    await stub(page)
    await page.setViewportSize({ width: 360, height: 780 })
    await open(page, 145)
    await shoot(page, 'R19', 'challenge-detail', 'phone', visible(page, 'actions-bar'))
    const box = await page.getByTestId('actions-bar').boundingBox()
    expect(box!.y + box!.height).toBeGreaterThan(650) // the footer sits at the bottom of the sheet
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
  })
})

test.describe('Rulings', () => {
  test('R20 none yet', async ({ page }) => {
    await stub(page, { rulings: [] })
    await page.goto(rp('/challenger/rulings'))
    await shoot(page, 'R20', 'rulings', 'none-yet', visible(page, 'rulings-empty'))
  })
  test('R21 the list', async ({ page }) => {
    await stub(page)
    await page.goto(rp('/challenger/rulings'))
    await shoot(page, 'R21', 'rulings', 'list', visible(page, 'rulings-list'))
  })
  test('R22 a pattern raised again because the cases doubled', async ({ page }) => {
    await stub(page, { rulings: [RULING(7, { case_count: 3 })], owner: [{ ...REVIEW_DETAIL, ...RAISED_AGAIN_CARD }] })
    await page.goto(rp('/challenger/rulings'))
    await shoot(page, 'R22', 'rulings', 'pattern-raised-again-because-cases-doubled', visible(page, 'ruling-again'))
  })
})

test.describe('Challenge this', () => {
  // The model row of the Challenger settings carries the button; the run page, a note and a reviewer row carry the same component.
  const settings = async (page: Page) => {
    await stub(page)
    await page.goto(rp('/challenger/145')) // makes alpha the last repo
    await expect(page.getByTestId('detail-title')).toBeVisible()
    await page.goto('/settings')
    await page.locator('#challenger').scrollIntoViewIfNeeded()
  }
  const button = (page: Page) => page.getByTestId('challenge-this').first()

  test('R41 the button', async ({ page }) => {
    await settings(page)
    await shoot(page, 'R41', 'challenge-this', 'button', async () => {
      await page.locator('#challenger').scrollIntoViewIfNeeded()
      await expect(button(page)).toBeVisible()
    })
  })

  test('R42 the dialog', async ({ page }) => {
    await settings(page)
    await button(page).click()
    await shoot(page, 'R42', 'challenge-this', 'dialog', async () => {
      await expect(page.getByTestId('ct-cost').first()).toContainText('A look costs at most $1.00')
    })
  })

  test('R43 a new card is made', async ({ page }) => {
    await settings(page)
    await button(page).click()
    await expect(page.getByText('Run 12/1 and its scorecard')).toBeVisible()
    await expect(page.getByTestId('ct-cost').first()).toContainText('left this week')
    await page.getByTestId('ct-start').click()
    await shoot(page, 'R43', 'challenge-this', 'new-card-made', async () => {
      await expect(page.getByText('Card ch-0150 made')).toBeVisible()
    })
  })
})

test.describe('Errors and edges', () => {
  test('R56 the fact check errors or times out', async ({ page }) => {
    await stub(page, { card: REVIEW_DETAIL, fc: FC_ERROR })
    await open(page, 148)
    await shoot(page, 'R56', 'errors-and-edges', 'fact-check-error-or-timeout', visible(page, 'fact-check-banner'))
  })

  test('R57 GitHub failed on ticket create', async ({ page }) => {
    await stub(page, { fail: { issue: { status: 502, detail: 'error: GitHub answered 502. next: retry in a minute' } } })
    await open(page, 145)
    await page.getByTestId('ticket-read-full').click()
    await page.getByTestId('accept').click()
    await shoot(page, 'R57', 'errors-and-edges', 'github-failed-on-ticket-create', async () => {
      await expect(page.getByTestId('ticket-error-banner')).toContainText('GitHub')
      await expect(page.getByTestId('ticket-draft')).toBeVisible()
    })
  })

  test('R58 Undo is no longer possible because the note changed', async ({ page }) => {
    await stub(page, { card: NOTE_DONE_DETAIL, fail: { undo: { status: 409, detail: 'error: the note changed since the Challenger retired it. next: edit the note by hand' } } })
    await open(page, 139)
    await page.getByTestId('undo').click()
    await shoot(page, 'R58', 'errors-and-edges', 'undo-no-longer-possible-because-note-changed', visible(page, 'undo-refused-banner'))
  })

  test('R68 a note the Challenger retired is reported with Undo', async ({ page }) => {
    await stub(page, { card: NOTE_DONE_DETAIL })
    await open(page, 139)
    await expect(page.getByTestId('undo')).toBeVisible()
    await expect(page.getByTestId('accept')).toHaveCount(0)
  })

  test('R73 a setting change shows its trade and waits for a click', async ({ page }) => {
    let accepted = 0
    await stub(page, { card: SETTING_DETAIL })
    await page.route('**/api/repos/alpha/challenges/*/accept', (route) => { accepted += 1; return route.fulfill({ json: SETTING_DETAIL }) })
    await open(page, 141)
    await expect(page.getByTestId('cost-trade')).toContainText('Fewer round trips')
    await expect(page.getByTestId('accept')).toHaveText('I changed it')
    await expect(page.getByTestId('settings-link')).toBeVisible()
    await expect(page.getByTestId('setting-note')).toContainText("mifal doesn't change it for you")
    expect(accepted).toBe(0)
  })

  // #1288: a look card without its own texts shows no What you get, and its trade is under What it costs
  for (const [name, size] of [['phone', { width: 390, height: 844 }], ['desktop', { width: 1440, height: 900 }]] as const) {
    test(`R75 a look card without its own texts shows What it costs, not What you get, on a ${name}`, async ({ page }) => {
      await page.setViewportSize(size)
      await stub(page, { card: { ...DRAFT_DETAIL, plain: { ...DRAFT_DETAIL.plain, gain: '' }, trade: 'It relies on the check being right.' } })
      await open(page, 145)
      await expect(page.getByTestId('plain-summary')).toBeVisible()
      await expect(page.getByTestId('plain-risk')).toBeVisible()
      await expect(page.getByTestId('plain-gain')).toHaveCount(0)
      await expect(page.getByTestId('plain-texts')).not.toContainText('What you get')
      await expect(page.getByTestId('cost')).toContainText('What it costs')
      await expect(page.getByTestId('cost-trade')).toContainText('It relies on the check being right.')
    })
  }

  // #1276: a card with a draft is `your_call` the moment the server makes it, so its button is there
  for (const [name, size] of [['phone', { width: 390, height: 844 }], ['desktop', { width: 1440, height: 900 }]] as const) {
    test(`R74 a new card with a draft shows Create ticket on a ${name}`, async ({ page }) => {
      await page.setViewportSize(size)
      await stub(page, { card: { ...DRAFT_DETAIL, state: 'your_call', created_at: '2026-12-21T09:00:00Z', updated_at: '2026-12-21T09:00:00Z' } })
      await open(page, 145)
      await expect(page.getByTestId('accept')).toHaveText('Create ticket')
      await expect(page.getByTestId('accept')).toBeVisible()
    })
  }

  test('R75 an own action is run by Do it and a refusal is shown with the reason', async ({ page }) => {
    const card = detail({ ...REVIEW_DETAIL, state: 'your_call', proposal_kind: 'own_action', action: 'queue_rewrite', action_note: 'runs/merge-checks-timeout.md' })
    await stub(page, { card })
    await page.route('**/api/repos/alpha/challenges/*/accept', (route) => route.fulfill({ status: 409, json: { detail: 'error: runs/merge-checks-timeout already waits for a re-check. next: nothing to do', reason: 'challenge_refused' } }))
    await open(page, card.id)
    await expect(page.getByTestId('action-words')).toHaveText('Queue the note for a rewrite')
    await expect(page.getByTestId('accept')).toHaveText('Do it')
    await page.getByTestId('accept').click()
    await expect(page.getByTestId('accept-error')).toContainText('already waits for a re-check')
    await expect(page.getByTestId('accept')).toBeVisible()
  })
})
