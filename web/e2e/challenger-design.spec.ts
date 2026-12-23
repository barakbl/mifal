// The Challenger as the design picked in #1197 (option A, board with drawer): the sign, the one header, the board, the card, the
// drawer, Rulings, Budget and what the board says in its edge cases (#1312 D1 to D20, D24, D25). The APIs are answered from the
// page, so each state is exact and nothing is paid. Screenshots (the whole page; 360 and desktop, light and dark) go to
// $MIFAL_SPEC_SHOTS_DIR through spec-shots.ts; the checks after each shot are the requirement's own words.
import { expect, test, type Page, type Route } from '@playwright/test'
import { APPLIED_DETAIL, check, detail, DRAFT_DETAIL, FC_ERROR, FC_FLIPPED, FC_HOLDS, RAISED_AGAIN_CARD, REVIEW_DETAIL, RULING, RULINGS, TESTING_DETAIL, UNDONE_DETAIL } from '../src/features/challenger/detailFixtures'
import { BUDGET_AT, BUDGET_UNDER, CLOSED_CARDS, FEW, LONG_QUESTION_CARD, MANY_EVIDENCE_CARD, NO_COST_CARD } from '../src/features/challenger/fixtures'
import type { Challenge, ChallengeBudget, ChallengeDetail, ChallengeDropped, FactCheckDetail, Ruling } from '../src/lib/api/types'
import { rp } from './helpers'
import { shoot } from './spec-shots'

test.describe.configure({ mode: 'serial' }) // the tests merge into one shots index.json

const json = (route: Route, body: unknown, status = 200) => route.fulfill({ status, json: body })

interface State {
  list: Challenge[]
  details: ChallengeDetail[]
  budget: ChallengeBudget
  dropped: ChallengeDropped
  rulings: Ruling[]
  fc: FactCheckDetail | null
  issue: 'ok' | 'fail'
  look: 'card' | 'fail'
}
interface Calls { issues: number; looks: unknown[]; accepted: number[] }

async function stub(page: Page, over: Partial<State> = {}): Promise<Calls> {
  const st: State = { list: FEW, details: [DRAFT_DETAIL], budget: BUDGET_UNDER, dropped: { dropped: 0 }, rulings: RULINGS, fc: FC_HOLDS, issue: 'ok', look: 'card', ...over }
  const calls: Calls = { issues: 0, looks: [], accepted: [] }
  await page.route('**/api/repos/alpha/fact-checks/**', (route) => json(route, st.fc))
  await page.route('**/api/repos/alpha/runs', (route) => json(route, [{ ticket: '12', seq: 1, kind: 'issue', status: 'succeeded', finished_at: '2026-12-19T10:00:00Z' }]))
  await page.route('**/api/repos/alpha/issues', (route) => {
    calls.issues += 1
    return st.issue === 'fail' ? json(route, { detail: 'error: GitHub answered 502. next: retry in a minute' }, 502) : json(route, { number: 1301, url: '', started: false, workflow: null })
  })
  await page.route('**/api/repos/alpha/challenges**', (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname.replace('/api/repos/alpha/challenges', '')
    if (path === '/budget') return json(route, st.budget)
    if (path === '/last-look') return json(route, null)
    if (path === '/dropped') return json(route, st.dropped)
    if (path === '/rulings') return json(route, st.rulings)
    if (path === '/look') {
      calls.looks.push(route.request().postDataJSON())
      return st.look === 'fail' ? json(route, { detail: 'error: the model timed out. next: try again' }, 500) : json(route, { outcome: 'card', challenge_id: 152, reason: '' })
    }
    const one = /^\/(\d+)(?:\/(\w+))?$/.exec(path)
    if (one) {
      const card = st.details.find((d) => d.id === Number(one[1]))
      if (!card) return json(route, { detail: `error: no challenge ${one[1]}. next: open one from the board` }, 404)
      if (one[2] === 'accept') { calls.accepted.push(card.id); return json(route, { ...card, state: 'applied' }) }
      return json(route, card)
    }
    return json(route, url.searchParams.get('target') === 'owner' ? st.list.filter((c) => c.target === 'owner') : st.list)
  })
  return calls
}

const noSideways = (page: Page) => expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
const board = (page: Page, query = '') => page.goto(`${rp('/challenger')}${query}`)
const seen = (page: Page, id: string) => async () => { await expect(page.getByTestId(id).first()).toBeVisible(); await noSideways(page) }
const COLS = ['new', 'testing', 'your_call', 'applied', 'closed']

test.describe('Board (D1 to D7, D10)', () => {
  test('D1 D3 D4 D7 D10 a few challenges: the sign, the filter row, five boxed columns, the cards and their state lines', async ({ page }) => {
    await stub(page)
    await board(page)
    await shoot(page, ['D1', 'D3', 'D4', 'D7', 'D10'], 'challenger-page', 'a-few-challenges', seen(page, 'challenge-145'))
    // D1: one sign, the diamond with "?", in the menu and next to the title
    await expect(page.getByTestId('challenger-header').getByTestId('challenger-mark')).toBeVisible()
    // D3: bold numbers, then one row: chips with icon and count, at its end "By cost" and "Challenge this…"
    await expect(page.getByTestId('challenger-numbers').locator('b')).toHaveCount(3)
    await expect(page.getByTestId('challenger-filters').getByRole('button')).toHaveCount(5)
    await expect(page.getByTestId('view-list')).toHaveText(/By cost/)
    await expect(page.getByTestId('challenge-this')).toHaveText(/Challenge this…/)
    // D4: five boxed columns, at least 248 px wide, caption on the title's line
    for (const c of COLS) expect((await page.getByTestId(`column-${c}`).boundingBox())!.width).toBeGreaterThanOrEqual(248)
    expect((await page.getByTestId('caption-your_call').boundingBox())!.y).toBeLessThan((await page.getByTestId('column-your_call').locator('article').first().boundingBox())!.y)
    // D7: the card, top to bottom
    const card = page.getByTestId('challenge-145')
    await expect(card.getByTestId('card-target')).toHaveText('Runs')
    await expect(card.getByTestId('card-id')).toHaveText('ch-0145')
    await expect(card.getByTestId('chip-evidence')).toContainText('Data · n=3')
    await expect(card.getByTestId('chip-cost')).toHaveText('$38.40/wk')
    const owner = page.getByTestId('challenge-141')
    await expect(owner.getByTestId('card-target')).toContainText('You· about you')
    await expect(owner.getByTestId('card-cases')).toContainText('cases in 30 days')
    // D10: the state lines
    await expect(card.getByTestId('card-footer')).toContainText(/Waiting \d+ days? for you/)
    await expect(page.getByTestId('challenge-148').getByTestId('card-footer')).toContainText('Fact check ran 20 Dec, 13:58')
    await expect(page.getByTestId('challenge-139').getByTestId('card-footer')).toContainText('Done by Challenger')
    await expect(page.getByTestId('challenge-139').getByTestId('card-undo')).toBeVisible()
    await expect(page.getByTestId('challenge-137').getByTestId('card-footer')).toContainText('Applied by you · #1194')
    await expect(page.getByTestId('challenge-133').getByTestId('outcome-pill')).toHaveText('Worked')
    // the page scrolls, not a column
    await expect(page.getByTestId('column-new')).toHaveCSS('overflow-y', 'visible')
  })

  test('D2 the header is the same on Board, Rulings and Budget, and a phone hides the sentence', async ({ page }) => {
    await stub(page)
    for (const [path, tab] of [['/challenger', 'board'], ['/challenger/rulings', 'rulings'], ['/challenger/budget', 'budget']] as const) {
      await page.goto(rp(path))
      await expect(page.getByTestId('challenger-header').locator('h1')).toHaveText('Challenger')
      await expect(page.getByTestId('challenger-sentence')).toContainText('alpha')
      await expect(page.getByTestId('budget-meter')).toBeVisible()
      await expect(page.getByTestId('challenger-tabs').getByTestId(`tab-${tab}`)).toHaveAttribute('aria-current', 'page')
    }
    await page.setViewportSize({ width: 360, height: 780 })
    await expect(page.getByTestId('challenger-sentence')).toBeHidden()
    await expect(page.getByRole('heading', { level: 1, name: 'Budget' })).toHaveCount(0) // no Budget title and no back link
  })

  test('D4 Closed shows 6 cards, then "Show N more"; a narrow window scrolls the board sideways, not the page', async ({ page }) => {
    const closed = Array.from({ length: 9 }, (_, i) => ({ ...CLOSED_CARDS[i % 4], id: 300 + i, updated_at: `2026-12-1${i}T09:00:00Z` }))
    await stub(page, { list: [...FEW.filter((c) => c.state !== 'closed'), ...closed] })
    await board(page)
    await shoot(page, 'D4', 'challenger-page', 'closed-show-more', async () => {
      await expect(page.locator('article').first()).toBeVisible() // the cards are in before we ask which tabs there are
      if (page.viewportSize()!.width < 768) { // a phone shows one column at a time; the layout follows the width, so wait for it
        await expect(page.getByTestId('column-tabs')).toBeVisible()
        await page.getByTestId('coltab-closed').click()
      } else {
        await expect(page.getByTestId('column-tabs')).toHaveCount(0)
      }
      await expect(page.getByTestId('closed-show-more')).toBeVisible()
    })
    await expect(page.getByTestId('column-closed').locator('article')).toHaveCount(6)
    await expect(page.getByTestId('closed-show-more')).toHaveText('Show 3 more')
    await page.setViewportSize({ width: 900, height: 800 })
    await noSideways(page)
    expect(await page.getByTestId('challenger-board').evaluate((el) => el.scrollWidth > el.clientWidth)).toBe(true)
    await page.getByTestId('closed-show-more').click()
    await expect(page.getByTestId('column-closed').locator('article')).toHaveCount(9)
  })

  test('D6 without cards the five columns stay; a filter without cards says "Nothing here"', async ({ page }) => {
    await stub(page, { list: [] })
    await board(page)
    await shoot(page, 'D6', 'challenger-page', 'no-cards', seen(page, 'challenger-on-banner'))
    await expect(page.getByTestId('challenger-on-banner')).toContainText('The Challenger is on.')
    for (const c of COLS) await expect(page.getByTestId(`empty-${c}`)).toHaveText('Nothing to doubt yet')
    await page.unroute('**/api/repos/alpha/challenges**')
    await stub(page, { list: [FEW[3]] })
    await board(page, '?target=setup')
    await shoot(page, 'D6', 'challenger-page', 'filter-empty', seen(page, 'empty-your_call'))
    for (const c of COLS) await expect(page.getByTestId(`empty-${c}`)).toHaveText('Nothing here')
  })

  test('D7 real cards: no cost known, 75 pieces of evidence and a question of 195 characters', async ({ page }) => {
    await stub(page, { list: [NO_COST_CARD, MANY_EVIDENCE_CARD, LONG_QUESTION_CARD] })
    await board(page)
    await shoot(page, 'D7', 'challenger-page', 'real-cards', seen(page, 'challenge-152'))
    await expect(page.getByTestId('challenge-151').getByTestId('chip-cost')).toHaveText('cost not known yet')
    await expect(page.getByTestId('challenge-152').getByTestId('chip-evidence')).toHaveText('Data · n=75')
    expect(await page.getByTestId('challenge-150').getByTestId('card-title').evaluate((el) => el.scrollHeight)).toBeGreaterThan(0)
  })

  test('D25 "3 challenges dropped this week" with "Show the 3" (title, reason)', async ({ page }) => {
    const items = [1, 2, 3].map((i) => ({ at: `2026-12-2${i - 1}T09:00:00Z`, title: `Do reviews repeat a finding (${i})?`, reason: `run ${900 + i}/1 does not exist` }))
    await stub(page, { dropped: { dropped: 3, items } })
    await board(page)
    await page.getByTestId('dropped-show').click()
    await shoot(page, 'D25', 'challenger-page', 'dropped-this-week', async () => { await expect(page.getByTestId('dropped-list')).toBeVisible(); await noSideways(page) })
    await expect(page.getByTestId('dropped-banner')).toContainText('3 challenges dropped this week')
    await expect(page.getByTestId('dropped-list').locator('li')).toHaveCount(3)
    await expect(page.getByTestId('dropped-list')).toContainText('does not exist')
  })
})

test.describe('Board on a phone (D5, D24)', () => {
  test.use({ viewport: { width: 360, height: 780 } })

  test('D5 a phone opens the board: tabs of the five columns with counts, Your call first, one column at a time', async ({ page }) => {
    await stub(page)
    await board(page)
    await expect(page.getByTestId('column-tabs')).toBeVisible()
    await expect(page.getByTestId('coltab-your_call')).toHaveAttribute('aria-selected', 'true')
    await expect(page.getByTestId('coltab-your_call')).toHaveText('Your call 2')
    await expect(page.getByTestId('column-your_call').locator('article')).toHaveCount(2)
    await expect(page.getByTestId('column-closed')).toHaveCount(0)
    await page.getByTestId('coltab-closed').click()
    await expect(page.getByTestId('column-closed').locator('article')).toHaveCount(4)
    await expect(page.getByTestId('column-your_call')).toHaveCount(0)
    await noSideways(page)
    for (const id of ['view-list', 'challenge-this', 'filter-all', 'coltab-new']) expect((await page.getByTestId(id).boundingBox())!.height, id).toBeGreaterThanOrEqual(44)
  })

  test('D24 Challenge this: an empty question says what to do; a new card is announced on the board and outlined', async ({ page }) => {
    await stub(page, { list: [...FEW, { ...FEW[0], id: 152, title: 'Why did #1190 need four review rounds?' }] })
    await board(page)
    await page.getByTestId('challenge-this').click()
    await page.getByTestId('ct-question').fill('') // the board's button suggests a question; an empty one says what to do
    await expect(page.getByTestId('ct-empty')).toHaveText('Ask a question: the card title is your doubt.')
    await page.getByTestId('ct-question').fill('Why did the last run cost what it did?')
    await expect(page.getByTestId('ct-empty')).toHaveCount(0)
    await page.getByTestId('ct-start').click()
    await expect(page.getByTestId('made-banner')).toContainText('Card ch-0152 made')
    await expect(page.getByTestId('challenge-152')).toHaveAttribute('data-selected', 'true')
  })
})

test.describe('Drawer (D8, D11 to D18, D24)', () => {
  test('D8 D14 fact check: the chip and the box have the color of their result; the real output with its exit code', async ({ page }) => {
    const flipped = { ...REVIEW_DETAIL, fact_check: { id: 7, result: 'flipped', at: '2026-12-20T09:14:00Z' } }
    const cases: [string, FactCheckDetail | null, ChallengeDetail, string][] = [
      ['holds', FC_HOLDS, { ...REVIEW_DETAIL, fact_check: { id: 7, result: 'holds', at: '2026-12-20T09:14:00Z' } }, 'Holds'],
      ['flipped', FC_FLIPPED, flipped, 'Flipped: the claim is no longer true'],
      ['error', FC_ERROR, { ...REVIEW_DETAIL, fact_check: { id: 7, result: 'error', at: '2026-12-20T09:14:00Z' } }, 'Error'],
      ['running', check(null), { ...TESTING_DETAIL, fact_check: { id: 7, result: 'running', at: null } }, 'The fact check is running'],
    ]
    for (const [name, fc, card, title] of cases) {
      await page.unrouteAll({ behavior: 'ignoreErrors' })
      await stub(page, { details: [card], fc })
      await page.goto(rp(`/challenger/${card.id}`))
      await shoot(page, name === 'flipped' ? ['D8', 'D14'] : 'D8', 'challenge-detail', name === 'flipped' ? 'fact-check-holds-flipped-error-running' : `fact-check-${name}`, async () => {
        await expect(page.getByTestId('fact-check-title')).toContainText(title)
        await expect(page.getByTestId('detail-header').getByTestId('chip-evidence')).toContainText(`Fact check · ${name}`)
        await noSideways(page)
      })
      await expect(page.getByTestId('detail-header').getByTestId('chip-evidence')).toHaveAttribute('data-result', name)
    }
    await page.unrouteAll({ behavior: 'ignoreErrors' })
    await stub(page, { details: [flipped], fc: FC_FLIPPED })
    await page.goto(rp(`/challenger/${flipped.id}`))
    await expect(page.getByTestId('fact-check-script')).toHaveCSS('white-space', 'pre') // one scrolling line
    await expect(page.getByTestId('fact-check-result')).toContainText('(exit')
    await expect(page.getByTestId('fact-check-ran')).toContainText('Dec')
  })

  test('D11 D12 the drawer: the board stays readable behind a dark layer, sections in order, the ticket draft', async ({ page }) => {
    await stub(page)
    await page.goto(rp('/challenger/145'))
    await shoot(page, ['D11', 'D12'], 'challenge-detail', 'ticket-draft-read-in-full-created-with-p', async () => {
      await expect(page.getByTestId('ticket-draft')).toBeVisible()
      await noSideways(page)
    })
    await expect(page.getByTestId('challenger-board')).toBeVisible()
    await expect(page.getByTestId('challenge-145')).toHaveAttribute('data-selected', 'true')
    await expect(page.getByTestId('challenge-drawer')).toHaveCSS('outline-style', 'none')
    const overlay = page.locator('[data-slot="sheet-overlay"]')
    expect(await overlay.evaluate((el) => getComputedStyle(el).backdropFilter)).toMatch(/none|^$/)
    const heads = await page.getByTestId('drawer-body').locator('h2').allTextContents()
    expect(heads.map((h) => h.trim())).toEqual(['Evidence', 'Proposal', 'The ugly line'])
    await expect(page.getByTestId('detail-header')).toContainText('Opened 16 Dec')
    await expect(page.getByTestId('proposal').getByTestId('cost')).toContainText('What it costs')
  })

  test('D13 evidence: 5 facts and 3 link chips, then "N more"', async ({ page }) => {
    await stub(page, { details: [detail(MANY_EVIDENCE_CARD)] })
    await page.goto(rp(`/challenger/${MANY_EVIDENCE_CARD.id}`))
    await shoot(page, 'D13', 'challenge-detail', 'evidence-many', seen(page, 'evidence-more-links'))
    await expect(page.getByTestId('evidence').locator('li')).toHaveCount(5)
    await expect(page.getByTestId('evidence').getByRole('link')).toHaveCount(3)
    await expect(page.getByTestId('evidence-more-links')).toHaveText('72 more')
  })

  test('D16 "The ugly line" is a tinted box with a thick left edge', async ({ page }) => {
    await stub(page)
    await page.goto(rp('/challenger/145'))
    await shoot(page, 'D16', 'challenge-detail', 'the-ugly-line', async () => {
      await page.getByTestId('ugly').scrollIntoViewIfNeeded()
      await expect(page.getByTestId('ugly')).toBeVisible()
    })
    await expect(page.getByTestId('ugly')).toHaveCSS('border-left-width', '4px')
    await expect(page.getByTestId('ugly').locator('p')).toHaveCSS('font-size', '14px')
  })

  test('D17 follow-through: expected, deadline, standing with the number now, end result', async ({ page }) => {
    const applied = { ...APPLIED_DETAIL, effect: { ...APPLIED_DETAIL.effect!, metric: 'rework_share', baseline: 0.4 }, standing: { value: 0.34, n: 12, since: '2026-12-15T09:00:00Z' } }
    await stub(page, { details: [applied], fc: null })
    await page.goto(rp(`/challenger/${applied.id}`))
    await shoot(page, 'D17', 'challenge-detail', 'follow-through', async () => { await page.getByTestId('follow-through').scrollIntoViewIfNeeded(); await expect(page.getByTestId('ft-number')).toBeVisible() })
    await expect(page.getByTestId('follow-through')).toContainText('Expected')
    await expect(page.getByTestId('follow-through')).toContainText('Deadline')
    await expect(page.getByTestId('ft-number')).toContainText('34% now, from 40% · from 12 runs')
    await expect(page.getByTestId('ft-outcome')).toContainText('Not decided yet')
  })

  test('D15 the ticket draft: Create ticket waits for "Read in full", then its steps; GitHub failing offers Try again and Copy draft', async ({ page, context }) => {
    await context.grantPermissions(['clipboard-read', 'clipboard-write'])
    const calls = await stub(page, { issue: 'fail' })
    await page.goto(rp('/challenger/145'))
    await expect(page.getByTestId('accept')).toBeDisabled()
    await expect(page.getByTestId('ticket-draft')).toContainText('Read the whole draft before you create it.')
    await page.getByTestId('ticket-read-full').click()
    await expect(page.getByTestId('ticket-read-full')).toHaveCount(0)
    await page.getByTestId('accept').click()
    await expect(page.getByTestId('ticket-error-banner')).toContainText('GitHub')
    expect(calls.issues).toBe(1)
    await page.getByTestId('ticket-copy').click()
    await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toContain('Done when the plan of a web ticket names a type file')
    await page.getByTestId('ticket-retry').click()
    await expect.poll(() => calls.issues).toBe(2)
    // the steps, while GitHub works
    await page.unrouteAll({ behavior: 'ignoreErrors' })
    let release: () => void = () => undefined
    const gate = new Promise<void>((r) => { release = r })
    await stub(page)
    await page.route('**/api/repos/alpha/issues', async (route) => { await gate; await route.fulfill({ json: { number: 1301, url: '', started: false, workflow: null } }).catch(() => undefined) })
    await page.goto(rp('/challenger/145'))
    await page.getByTestId('ticket-read-full').click()
    await page.getByTestId('accept').click()
    await expect(page.getByTestId('ticket-progress')).toContainText('Draft saved')
    await expect(page.getByTestId('ticket-progress')).toContainText('Creating the issue on GitHub')
    await expect(page.getByTestId('ticket-progress')).toContainText('#… created and linked')
    release()
  })

  test('D18 an undone card stands in Closed; its drawer starts with "Undone 19 Dec, 10:00." and says Undone', async ({ page }) => {
    await stub(page, { list: [...FEW.filter((c) => c.id !== 139), UNDONE_DETAIL], details: [UNDONE_DETAIL] })
    await board(page)
    await expect(page.getByTestId('column-closed').getByTestId(`challenge-${UNDONE_DETAIL.id}`)).toBeVisible()
    await expect(page.getByTestId(`challenge-${UNDONE_DETAIL.id}`).getByTestId('outcome-pill')).toHaveText('Undone')
    await page.getByTestId(`challenge-${UNDONE_DETAIL.id}`).getByRole('link').click()
    await expect(page.getByTestId('undone')).toContainText(/^Undone 19 Dec, 10:00\./)
    await expect(page.getByTestId('detail-state')).toHaveText('Undone')
    await expect(page.getByTestId('challenge-drawer')).not.toContainText('Applied')
  })

  test('D24 a failed look at a card: "Try the look again" in its drawer, Retry on the card', async ({ page }) => {
    await stub(page, { look: 'fail', details: [{ ...DRAFT_DETAIL, evidence: [{ type: 'run', ref: '1171/1', fact: 'x' }] }] })
    await page.goto(rp('/challenger/145'))
    await page.getByTestId('look-closer').click()
    await expect(page.getByTestId('look-failed')).toContainText('the model timed out')
    await page.getByTestId('drawer-close').click()
    await expect(page.getByTestId('challenge-145').getByTestId('card-error')).toContainText('the model timed out')
    await expect(page.getByTestId('challenge-145').getByRole('button', { name: 'Retry' })).toBeVisible()
    await page.getByTestId('challenge-145').getByRole('link').click()
    await expect(page.getByTestId('look-again')).toHaveText('Try the look again')
  })
})

test.describe('Rulings and Budget (D2, D19, D20)', () => {
  test('D2 D19 rulings: list and header share a width; "3 cases then · 7 now"; raised again is outlined with its notice', async ({ page }) => {
    const raised = { ...RAISED_AGAIN_CARD, evidence: Array.from({ length: 7 }, (_, i) => ({ type: 'run', ref: `${200 + i}/1`, fact: 'two review rounds' })) }
    await stub(page, { list: [...FEW, raised], rulings: [RULING(7), RULINGS[1]] })
    await page.goto(rp('/challenger/rulings'))
    await shoot(page, ['D2', 'D19'], 'rulings', 'pattern-raised-again-because-cases-doubl', seen(page, 'ruling-again'))
    await expect(page.getByTestId('ruling-again')).toContainText('Raised again: the cases more than doubled, from 3 to 7 in 30 days.')
    await expect(page.getByTestId('ruling-cases').first()).toHaveText('3 cases then · 7 now')
    await expect(page.getByTestId('ruling-keep')).toHaveText('Keep the ruling')
    await expect(page.getByTestId('ruling-look')).toContainText('Look at the 7 cases')
    await expect(page.getByTestId('ruling-revoke').first()).toBeVisible()
    const head = (await page.getByTestId('challenger-header').boundingBox())!
    const list = (await page.getByTestId('rulings-list').boundingBox())!
    expect(Math.abs(head.width - list.width)).toBeLessThanOrEqual(1)
  })

  test('D2 D20 budget at the cap: two columns; By kind with free work, Ledger, By challenge as links, Past weeks with the cap line', async ({ page }) => {
    await stub(page, { budget: BUDGET_AT })
    await page.goto(rp('/challenger/budget'))
    await shoot(page, ['D2', 'D20'], 'budget', 'at-cap', seen(page, 'budget-weeks'))
    await expect(page.getByTestId('budget-meter')).toHaveAttribute('data-level', 'at')
    await expect(page.getByTestId('budget-meter')).not.toContainText('paid work stops until next week') // no line about the cap
    await expect(page.getByTestId('cap-banner')).toContainText('At the cap: $25.00 of $25.')
    await expect(page.getByTestId('budget-by-kind')).toContainText('Fact check runsfree')
    await expect(page.getByTestId('budget-ledger')).toContainText('Sonnet 5.5')
    await expect(page.getByTestId('budget-by-challenge').getByRole('link').first()).toHaveText('ch-0145')
    await expect(page.getByTestId('cap-line')).toBeVisible()
    await expect(page.getByTestId('week-bar').last()).toHaveAttribute('data-at-cap', 'true')
    const [left, right] = await Promise.all([page.getByTestId('budget-by-kind').boundingBox(), page.getByTestId('budget-by-challenge').boundingBox()])
    expect(right!.x).toBeGreaterThan(left!.x + left!.width - 1) // desktop: two columns
    await page.setViewportSize({ width: 360, height: 780 })
    await noSideways(page)
    const [kind, challenge] = await Promise.all([page.getByTestId('budget-by-kind').boundingBox(), page.getByTestId('budget-by-challenge').boundingBox()])
    expect(challenge!.y).toBeGreaterThan(kind!.y) // one column on a phone
  })
})
