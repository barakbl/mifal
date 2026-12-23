// The Challenger on the dashboard, the daily, the Inbox and Knowledge (#1203, docs/challenger.md). The APIs are answered
// from the page (`page.route`) per state, so each state is exact; the numbers, the seat, the Inbox items and the fact
// check states are built and tested on the server. Screenshots (360 and desktop, light and dark) go to
// $MIFAL_SPEC_SHOTS_DIR through spec-shots.ts.
import { expect, test, type Page, type Route } from '@playwright/test'
import { DONE_BY_CHALLENGER_CARD, FEW } from '../src/features/challenger/fixtures'
import {
  FACT_CHECKS, NOTE_IDS, OWN, challengerNumbers, inboxOwner, inboxRetired, inboxYourCall, markers, retiredAction,
} from '../src/features/challenger/screensFixtures'
import { recap } from '../src/features/daily/testData'
import { view as dailyView } from '../src/features/daily/fixtures'
import { makeAttention } from '../src/features/inbox/fixtures'
import { bnote, view as brainView } from '../src/features/knowledge/testData'
import type { AttentionItem, ChallengerOwn, DailyEntry, FactCheck } from '../src/lib/api/types'
import { rp } from './helpers'
import { shoot } from './spec-shots'

// One worker writes the shots index (spec-shots.ts), as in idea-detail.spec.ts.
test.describe.configure({ mode: 'serial' })

const NOW = Date.now()
const json = (route: Route, body: unknown, status = 200) => route.fulfill({ status, json: body })
const get = (path: string | RegExp) => (u: URL) => (typeof path === 'string' ? u.pathname === path : path.test(u.pathname))

async function dashboardStub(page: Page, kind: 'all' | 'one' | 'few', own: ChallengerOwn = OWN) {
  await page.route(get('/api/dashboard/challenger'), (r) => json(r, challengerNumbers(NOW, kind)))
  await page.route(get('/api/dashboard/challenger/own'), (r) => json(r, own))
  await page.route(get(/^\/api\/repos\/[^/]+\/challenges\/markers$/), (r) => json(r, r.request().url().includes('/alpha/') ? markers(NOW) : []))
}

// the section is below the lanes and panels: bring it into the shot
const lead = (page: Page) => async () => {
  await expect(page.getByTestId('challenger-section')).toBeVisible()
  await expect(page.getByTestId('challenger-own')).toBeVisible()
  await page.getByTestId('challenger-section').scrollIntoViewIfNeeded()
  await page.getByTestId('challenger-section').evaluate((el) => el.scrollIntoView({ block: 'start' }))
}

test.describe('Dashboard', () => {
  test('R31 not enough data: one message with the count, no chart, the own numbers still show', async ({ page }) => {
    await dashboardStub(page, 'few')
    await page.goto('/dashboard?repo=alpha')
    await shoot(page, 'R31', 'dashboard-challenger-section', 'not-enough-data', async () => {
      await expect(page.getByTestId('challenger-not-enough')).toContainText('6 of 10 merged tickets so far')
      await lead(page)()
    })
    await expect(page.getByTestId('challenger-chart')).toHaveCount(0)
    await expect(page.getByTestId('challenger-tiles')).toHaveCount(0)
  })

  test('R32 one repo: the chart with its applied markers and the tiles, no repo table', async ({ page }) => {
    await dashboardStub(page, 'one')
    await page.goto('/dashboard?repo=alpha')
    await shoot(page, 'R32', 'dashboard-challenger-section', 'one-repo', async () => {
      await expect(page.getByTestId('lead-value')).toHaveText('61%')
      await expect(page.getByTestId('challenger-marker')).toHaveCount(2)
      await lead(page)()
    })
    await expect(page.getByTestId('challenger-repos')).toHaveCount(0)
  })

  test('R33 all repos: the lead number, the markers and the table of repos', async ({ page }) => {
    await dashboardStub(page, 'all')
    await page.goto('/dashboard')
    await shoot(page, 'R33', 'dashboard-challenger-section', 'all-repos', async () => {
      await expect(page.getByTestId('lead-value')).toHaveText('62%')
      await expect(page.getByTestId('challenger-repos')).toBeVisible()
      await lead(page)()
    })
    await expect(page.getByTestId('challenger-repo-alpha')).toContainText('61%')
    await expect(page.getByTestId('challenger-repo-beta')).toContainText('64%')
  })

  test('R34 phone: the chart is full width and the tiles are two columns, with no sideways scroll', async ({ page }) => {
    await dashboardStub(page, 'all')
    await page.setViewportSize({ width: 360, height: 780 })
    await page.goto('/dashboard')
    await expect(page.getByTestId('challenger-tiles')).toBeVisible()
    const box = async (id: string) => (await page.getByTestId(id).boundingBox())!
    const rework = await box('tile-rework')
    const cost = await box('tile-cost')
    expect(Math.abs(rework.y - cost.y)).toBeLessThan(2) // side by side: two columns
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true)
    await shoot(page, 'R34', 'dashboard-challenger-section', 'phone', lead(page))
  })

  test('R64 the five numbers: clean pass rate, rework share, cost per merged ticket, brain weight, runs needing help', async ({ page }) => {
    await dashboardStub(page, 'all')
    await page.goto('/dashboard')
    await shoot(page, 'R64', 'dashboard-challenger-section', 'all-repos', lead(page))
    await expect(page.getByTestId('lead-value')).toHaveText('62%')
    await expect(page.getByTestId('challenger-lead')).toContainText('919 runs')
    await expect(page.getByTestId('tile-rework')).toContainText('38%')
    await expect(page.getByTestId('tile-cost')).toContainText('$9.62')
    await expect(page.getByTestId('tile-brain')).toContainText('4.1k tokens a run')
    await expect(page.getByTestId('tile-help')).toContainText('23')
    await expect(page.getByTestId('tile-help')).toContainText('2.5% of 919 runs')
  })

  test('R65 the Challenger’s own numbers and the two gains, kept apart', async ({ page }) => {
    await dashboardStub(page, 'all')
    await page.goto('/dashboard')
    await shoot(page, 'R65', 'dashboard-challenger-section', 'all-repos', lead(page))
    const want: Record<string, string> = {
      'own-opened': '46', 'own-proven': '19', 'own-not-proven': '8', 'own-accepted': '11', 'own-dismissed': '6', 'own-done': '7', 'own-undone': '1',
      'own-hit': '41%', 'own-oldest': '4 days',
    }
    for (const [id, text] of Object.entries(want)) await expect(page.getByTestId(id)).toContainText(text)
    await expect(page.getByTestId('gain-measured')).toContainText('$61 a week')
    await expect(page.getByTestId('gain-estimated')).toContainText('≈ $118 a week')
    await expect(page.getByTestId('gain-estimated')).toContainText('never added to measured')
  })
})

const seatEntry = (over: Partial<DailyEntry> = {}): DailyEntry => ({
  id: 3, at: '2026-12-20T09:35:00', kind: 'agent_report', speaker: 'Challenger', agent: 'challenger', ticket: null, in_progress: false,
  text: 'Three you can answer in a minute.', data: { challenges: [145, 141, 148] }, ...over,
})
const coderEntry: DailyEntry = {
  id: 2, at: '2026-12-20T09:32:00', kind: 'agent_report', speaker: 'Manager', agent: 'manager', ticket: null, in_progress: false,
  text: '27 of 31 runs merged. Two failed the same way: checks-timeout in the merge tests.', data: {},
}

async function dailyStub(page: Page, challenger: { new: number; proven: number; retired: number }, entries: DailyEntry[] = [coderEntry, seatEntry()]) {
  await page.route(get('/api/repos/alpha/dailies/9001'), (route) => {
    if (route.request().method() !== 'GET') return route.fallback()
    return json(route, dailyView(9001, { entries, recap: recap({ challenger: { ...challenger, spent_usd: 6.4, cap_usd: 25 } }), participant_list: [] }))
  })
  await page.route('**/api/repos/alpha/challenges**', (r) => json(r, FEW))
}

test.describe('Daily', () => {
  test('R35 the recap line: one line at the top, in the words of the server', async ({ page }) => {
    await dailyStub(page, { new: 2, proven: 1, retired: 1 })
    await page.goto(rp('/dailies/9001'))
    await shoot(page, 'R35', 'daily-recap-and-stand-up-seat', 'recap-line', async () => { await expect(page.getByTestId('recap-challenger')).toBeVisible() })
    await expect(page.getByTestId('recap-challenger')).toHaveText('Challenger: 2 new, 1 proven and waiting for you, retired 1 note, $6.40 of $25 used')
  })

  test('R36 nothing to say: no line and no empty slot', async ({ page }) => {
    await dailyStub(page, { new: 0, proven: 0, retired: 0 })
    await page.goto(rp('/dailies/9001'))
    await shoot(page, 'R36', 'daily-recap-and-stand-up-seat', 'no-line-when-nothing-to-say', async () => { await expect(page.getByTestId('daily-recap-section')).toBeVisible() })
    await expect(page.getByTestId('recap-challenger')).toHaveCount(0)
  })

  test('R37 the stand-up seat speaks last and names three challenges with evidence and cost', async ({ page }) => {
    await dailyStub(page, { new: 2, proven: 1, retired: 0 })
    await page.goto(rp('/dailies/9001'))
    await shoot(page, 'R37', 'daily-recap-and-stand-up-seat', 'stand-up-seat', async () => {
      await expect(page.getByTestId('daily-transcript')).toBeAttached() // the page has loaded
      const tab = page.getByRole('tab', { name: 'Transcript' })
      if (await tab.isVisible()) { await tab.click(); await expect(tab).toHaveAttribute('aria-selected', 'true') } // on a phone the transcript is a tab
      await expect(page.getByTestId('challenger-seat')).toBeVisible()
      await page.getByTestId('challenger-seat').scrollIntoViewIfNeeded()
    })
    await shoot(page, 'D25', 'daily', 'challenger-seat', async () => { await expect(page.getByTestId('challenger-seat')).toBeVisible(); await page.getByTestId('challenger-seat').scrollIntoViewIfNeeded() })
    await expect(page.getByTestId('challenger-seat').locator('xpath=ancestor::*[contains(@data-testid,"daily-entry")][1]').getByTestId('challenger-mark')).toBeVisible()
    await expect(page.getByTestId('seat-last')).toHaveText('speaks last')
    await expect(page.getByTestId('challenger-seat').getByRole('listitem')).toHaveCount(3)
    await expect(page.getByTestId('seat-challenge-145').getByTestId('chip-evidence')).toContainText('Data')
    await expect(page.getByTestId('seat-challenge-145').getByTestId('chip-cost')).toHaveAttribute('data-basis', 'measured')
    await expect(page.getByTestId('seat-nothing-else')).toHaveText('Nothing else from me today.')
    // it is the last entry of the transcript
    await expect(page.getByTestId('daily-entry-agent_report').last()).toContainText('Challenger')
  })
})

async function inboxStub(page: Page, items: AttentionItem[]) {
  await page.route(get('/api/attention'), (r) => json(r, makeAttention(items)))
}

test.describe('Inbox', () => {
  test('R38 your call: the question, the claim, the chips, Read and decide and Dismiss…', async ({ page }) => {
    await inboxStub(page, [inboxYourCall(NOW)])
    await page.goto('/inbox')
    await shoot(page, 'R38', 'inbox', 'your-call', async () => { await expect(page.locator('[data-look="your_call"]')).toBeVisible() })
    const row = page.locator('[data-look="your_call"]')
    await expect(row.getByTestId('inbox-title')).toContainText('second code round')
    await expect(row.getByTestId('inbox-action')).toHaveText('Read and decide')
    await expect(row.getByTestId('challenger-dismiss')).toBeVisible()
  })

  test('R39 owner card: the cases and the hint that a dismissal becomes a ruling', async ({ page }) => {
    await inboxStub(page, [inboxOwner(NOW)])
    await page.goto('/inbox')
    await shoot(page, 'R39', 'inbox', 'owner-card', async () => { await expect(page.locator('[data-look="owner"]')).toBeVisible() })
    const row = page.locator('[data-look="owner"]')
    await expect(row.getByTestId('inbox-kind')).toHaveText('About you')
    await expect(row.getByTestId('owner-cases')).toContainText('#1102')
    await expect(row.getByTestId('owner-cases')).toContainText('4 cases in 30 days')
    await expect(row).toContainText('Dismiss with a reason and it becomes a ruling.')
    await expect(row.getByTestId('inbox-action')).toHaveText('See the cases')
  })

  test('R40 retired-note notice: Undo and its date; Undo puts the note back', async ({ page }) => {
    await inboxStub(page, [inboxRetired(NOW)])
    let undone = 0
    await page.route(get('/api/repos/alpha/challenges/actions/9/undo'), (r) => { undone += 1; return json(r, { undone: true, event: 9, action: 'retire_note', note: 'n' }) })
    await page.goto('/inbox')
    await shoot(page, 'R40', 'inbox', 'retired-note-notice', async () => { await expect(page.locator('[data-look="retired_note"]')).toBeVisible() })
    const row = page.locator('[data-look="retired_note"]')
    await expect(row.getByTestId('inbox-title')).toContainText('“eifo deploys need the VM restarted”')
    await expect(row.getByTestId('inbox-summary')).toContainText('Its fact check flipped')
    await expect(row.getByTestId('inbox-until')).toBeVisible()
    await row.getByTestId('inbox-undo').click()
    await expect(row.getByTestId('inbox-result')).toContainText('is back')
    expect(undone).toBe(1)
  })
})

async function knowledgeStub(page: Page, checks: FactCheck[], retired = false) {
  const note = (id: string, title: string) => bnote({ id, path: `${id}.md`, title, type: 'gotcha', summary: '' })
  await page.route(get('/api/repos/alpha/brain'), (r) => json(r, brainView([], {
    notes: [
      note(NOTE_IDS.holds, 'Poll with a deadline, never sleep'), note(NOTE_IDS.flipped, 'eifo deploys need the VM restarted'),
      note(NOTE_IDS.running, 'Merge checks time out after 20 minutes'), note(NOTE_IDS.none, 'Prefer small functions'),
    ],
  })))
  await page.route(get('/api/repos/alpha/fact-checks'), (r) => json(r, checks))
  // D25: the card whose fact check this is, for "See ch-0139" at a flipped note
  await page.route(get('/api/repos/alpha/challenges'), (r) => json(r, [{ ...DONE_BY_CHALLENGER_CARD, fact_check: { id: 2, result: 'flipped', at: '2026-12-18T08:40:00Z' } }]))
  let list = retired ? [retiredAction(NOW)] : []
  await page.route(get('/api/repos/alpha/challenges/actions'), (r) => json(r, { count: list.length, limit: 5, actions: list }))
  await page.route(get('/api/repos/alpha/challenges/actions/9/undo'), (r) => { list = []; return json(r, { undone: true, event: 9, action: 'retire_note', note: 'n' }) })
}

const noteBadge = (page: Page, id: string) => page.getByTestId(`note-${id}`).getByTestId('note-fact-check')

test.describe('Knowledge', () => {
  test('R44 holds: a check that still holds is a badge on the note', async ({ page }) => {
    await knowledgeStub(page, FACT_CHECKS)
    await page.goto(rp('/knowledge'))
    await shoot(page, 'R44', 'knowledge-page-additions', 'holds', async () => { await expect(noteBadge(page, NOTE_IDS.holds)).toContainText('Fact check · holds'); await noteBadge(page, NOTE_IDS.holds).scrollIntoViewIfNeeded() })
    await expect(noteBadge(page, NOTE_IDS.running)).toContainText('Fact check · running')
  })

  test('R45 flipped: the badge is red and the row says the claim is no longer true', async ({ page }) => {
    await knowledgeStub(page, FACT_CHECKS)
    await page.goto(rp('/knowledge'))
    await shoot(page, 'R45', 'knowledge-page-additions', 'flipped', async () => { await expect(noteBadge(page, NOTE_IDS.flipped)).toContainText('Fact check · flipped'); await noteBadge(page, NOTE_IDS.flipped).scrollIntoViewIfNeeded() })
    await expect(page.getByTestId(`note-${NOTE_IDS.flipped}`).getByTestId('fact-flipped-note')).toContainText('The claim is no longer true')
    await expect(page.getByTestId(`note-${NOTE_IDS.flipped}`).getByTestId('see-card')).toHaveText('See ch-0139')
    await shoot(page, 'D25', 'knowledge', 'flipped-note', async () => { await expect(noteBadge(page, NOTE_IDS.flipped)).toContainText('Fact check · flipped'); await noteBadge(page, NOTE_IDS.flipped).scrollIntoViewIfNeeded() })
  })

  test('R46 none: a note with no check says so, and no section of retired notes is drawn', async ({ page }) => {
    await knowledgeStub(page, [])
    await page.goto(rp('/knowledge'))
    await shoot(page, 'R46', 'knowledge-page-additions', 'none', async () => { await expect(noteBadge(page, NOTE_IDS.none)).toContainText('No fact check'); await noteBadge(page, NOTE_IDS.none).scrollIntoViewIfNeeded() })
    await expect(page.getByTestId('retired-by-challenger')).toHaveCount(0)
  })

  test('R47 retired with Undo: the reason, the date, and Undo puts the note back', async ({ page }) => {
    await knowledgeStub(page, FACT_CHECKS, true)
    await page.goto(rp('/knowledge'))
    await shoot(page, 'R47', 'knowledge-page-additions', 'retired-with-undo', async () => { await expect(page.getByTestId('retired-by-challenger-9')).toBeVisible(); await page.getByTestId('retired-by-challenger-9').scrollIntoViewIfNeeded() })
    const card = page.getByTestId('retired-by-challenger-9')
    await expect(card).toContainText('Retired by the Challenger')
    await expect(card).toContainText('ch-0139')
    await expect(card.getByTestId('retired-by-challenger-why')).toContainText('Its fact check flipped')
    await card.getByTestId('retired-by-challenger-undo').click()
    await expect(page.getByTestId('retired-by-challenger')).toHaveCount(0)
  })
})
