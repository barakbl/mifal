// A card opens in a drawer over the board (#1281, design #1197 option A): a sheet on the right, full screen on a phone. The APIs
// are answered from the page, so each state is exact and nothing is paid. Desktop and a 360 px phone.
import { expect, test, type Page, type Route } from '@playwright/test'
import { detail, DRAFT_DETAIL } from '../src/features/challenger/detailFixtures'
import { BUDGET_UNDER, FEW, OWNER_CARD, YOUR_CALL_CARD } from '../src/features/challenger/fixtures'
import { inboxYourCall } from '../src/features/challenger/screensFixtures'
import { makeAttention } from '../src/features/inbox/fixtures'
import type { ChallengeDetail } from '../src/lib/api/types'
import { rp } from './helpers'

const json = (route: Route, body: unknown, status = 200) => route.fulfill({ status, json: body })
const SIZES = [{ name: 'desktop', width: 1280, height: 800 }, { name: 'phone', width: 360, height: 780 }]
const CARD = DRAFT_DETAIL // id 145, a run card with a ticket draft

interface Calls { accept: number[]; undo: number[]; dismiss: { id: number; reason: string }[]; look: unknown[]; issues: number }

async function stub(page: Page, cards: Record<number, ChallengeDetail> = { [CARD.id]: CARD }, calls: Calls = { accept: [], undo: [], dismiss: [], look: [], issues: 0 }) {
  await page.route('**/api/repos/alpha/fact-checks/**', (route) => json(route, null))
  await page.route('**/api/repos/alpha/runs', (route) => json(route, [{ ticket: '12', seq: 1, kind: 'issue', status: 'succeeded', finished_at: '2026-12-19T10:00:00Z' }]))
  await page.route('**/api/repos/alpha/issues', (route) => { calls.issues += 1; return json(route, { number: 1301, url: '', started: false, workflow: null }) })
  await page.route('**/api/attention', (route) => json(route, makeAttention([inboxYourCall(Date.now())])))
  await page.route('**/api/repos/alpha/challenges**', async (route) => {
    const path = new URL(route.request().url()).pathname.replace('/api/repos/alpha/challenges', '')
    if (path === '/budget') return json(route, BUDGET_UNDER)
    if (path === '/last-look') return json(route, null)
    if (path === '/dropped') return json(route, { dropped: 0 })
    if (path === '/look') { calls.look.push(route.request().postDataJSON()); return json(route, { outcome: 'joined', challenge_id: CARD.id, reason: '' }) }
    const m = /^\/(\d+)(?:\/(\w+))?$/.exec(path)
    if (m) {
      const id = Number(m[1])
      const card = cards[id]
      if (!card) return json(route, { detail: `error: no challenge ${id}. next: open one from the board` }, 404)
      if (m[2] === 'accept') { calls.accept.push(id); return json(route, { ...card, state: 'applied' }) }
      if (m[2] === 'undo') { calls.undo.push(id); return json(route, { ...card, state: 'closed' }) }
      if (m[2] === 'dismiss') { calls.dismiss.push({ id, reason: (route.request().postDataJSON() as { reason: string }).reason }); return json(route, { ...card, state: 'closed' }) }
      return json(route, card)
    }
    return json(route, FEW)
  })
  return calls
}

const noSideways = (page: Page) => expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)

for (const size of SIZES) {
  test.describe(`The drawer (${size.name})`, () => {
    test.use({ viewport: { width: size.width, height: size.height } })
    const phone = size.name === 'phone'

    test('a click opens the drawer over the board; Esc, close and Back return to the same filter and focus the card', async ({ page }) => {
      await stub(page)
      await page.goto(`${rp('/challenger')}?target=run&view=list`)
      const link = page.locator(`[data-testid="challenge-${CARD.id}"] a`)
      await link.click()
      const drawer = page.getByTestId('challenge-drawer')
      await expect(drawer).toBeVisible()
      await expect(page).toHaveURL(new RegExp(`/challenger/${CARD.id}\\?target=run&view=list$`))
      await expect(page.getByTestId('challenger-list')).toBeAttached() // the board (by cost here) stays under the drawer
      await expect(page.getByTestId('plain-summary')).toHaveText(CARD.plain.summary)
      if (phone) expect((await drawer.boundingBox())!.width).toBeGreaterThanOrEqual(size.width - 1)
      else expect((await drawer.boundingBox())!.width).toBeLessThanOrEqual(521)

      for (const close of [() => page.keyboard.press('Escape'), () => page.getByTestId('drawer-close').click(), () => page.goBack()]) {
        await close()
        await expect(drawer).toBeHidden()
        await expect(page).toHaveURL(new RegExp('/challenger\\?target=run&view=list$'))
        await expect(page.getByTestId('filter-run')).toHaveAttribute('aria-pressed', 'true')
        await expect(link).toBeFocused()
        if (close !== undefined) { await link.click(); await expect(drawer).toBeVisible() }
      }
    })

    test('a direct address and a link of the Inbox open the board with the drawer', async ({ page }) => {
      await stub(page)
      await page.goto(rp(`/challenger/${CARD.id}`))
      await expect(page.getByTestId('challenge-drawer')).toBeVisible()
      await expect(page.getByTestId('detail-title')).toHaveText(CARD.title)
      await page.reload()
      await expect(page.getByTestId('detail-title')).toHaveText(CARD.title)
      await page.keyboard.press('Escape')
      await expect(page).toHaveURL(/\/challenger$/)
      await expect(page.getByTestId(`challenge-${CARD.id}`)).toBeVisible()

      await page.goto('/inbox')
      await page.locator('[data-look="your_call"]').getByTestId('inbox-action').click()
      await expect(page.getByTestId('challenge-drawer')).toBeVisible()
      await expect(page).toHaveURL(new RegExp(`/challenger/${YOUR_CALL_CARD.id}$`))
    })

    test('an unknown card says so in the drawer', async ({ page }) => {
      await stub(page)
      await page.goto(rp('/challenger/9999'))
      await expect(page.getByTestId('challenge-drawer')).toContainText('no challenge 9999')
    })

    test('no sideways scroll, touch targets of 44 px, light and dark', async ({ page }) => {
      await stub(page, { [CARD.id]: { ...CARD, proposal_text: `${CARD.proposal_text}\n\n${'a-very-long-unbroken-word-'.repeat(8)}` } })
      for (const theme of ['light', 'dark'] as const) {
        await page.emulateMedia({ colorScheme: theme })
        await page.goto(rp(`/challenger/${CARD.id}`))
        await page.evaluate((t) => document.documentElement.classList.toggle('dark', t === 'dark'), theme)
        await expect(page.getByTestId('drawer-footer')).toBeVisible()
        await noSideways(page)
        const drawerOverflow = await page.getByTestId('challenge-drawer').evaluate((el) => el.scrollWidth - el.clientWidth)
        expect(drawerOverflow).toBeLessThanOrEqual(0)
        if (phone) {
          for (const id of ['accept', 'dismiss-open', 'look-closer', 'button-help', 'drawer-close']) {
            const box = await page.getByTestId(id).boundingBox()
            expect(box!.height, id).toBeGreaterThanOrEqual(44)
            expect(box!.width, id).toBeGreaterThanOrEqual(44)
          }
        }
      }
    })

    test('the "?" opens by click, lists the buttons shown, and does not cover them; Esc and a click outside close it', async ({ page }) => {
      await stub(page)
      await page.goto(rp(`/challenger/${CARD.id}`))
      const help = page.getByTestId('button-help')
      await expect(help).toHaveAccessibleName('What do these buttons do?')
      await help.click()
      const pop = page.getByTestId('button-help-popover')
      await expect(pop).toBeVisible()
      await expect(pop).toContainText('Create ticket:')
      await expect(pop).toContainText('Dismiss:')
      await expect(pop).toContainText('Look closer:')
      await expect(pop).not.toContainText('Undo:')
      await page.waitForFunction(() => document.getAnimations().every((a) => a.effect?.getComputedTiming().iterations === Infinity || a.playState === 'finished')) // a spinner on a card behind never ends // it slides in
      const popBox = (await pop.boundingBox())!
      for (const id of ['accept', 'dismiss-open', 'look-closer']) {
        const b = (await page.getByTestId(id).boundingBox())!
        expect(popBox.y + popBox.height, `${id} is not covered`).toBeLessThanOrEqual(b.y + 1)
      }
      await page.keyboard.press('Escape')
      await expect(pop).toBeHidden()
      await expect(page.getByTestId('challenge-drawer')).toBeVisible() // Esc closed the popover, not the drawer
      await help.focus()
      await page.keyboard.press('Enter')
      await expect(pop).toBeVisible()
      await page.getByTestId('detail-title').click()
      await expect(pop).toBeHidden()
    })

    test('Create ticket, Dismiss with an empty reason refused, and Look closer work in the drawer', async ({ page }) => {
      const calls = await stub(page)
      await page.goto(rp(`/challenger/${CARD.id}`))
      await page.getByTestId('look-closer').click()
      await expect.poll(() => calls.look).toEqual([{ challenge_id: CARD.id }])
      await page.getByTestId('dismiss-open').click()
      await page.getByTestId('dismiss-submit').click()
      await expect(page.getByTestId('dismiss-error')).toContainText('a dismissal needs a reason')
      expect(calls.dismiss).toEqual([])
      await page.getByTestId('dismiss-reason').fill('already decided')
      await page.getByTestId('dismiss-submit').click()
      await expect.poll(() => calls.dismiss).toEqual([{ id: CARD.id, reason: 'already decided' }])
      await page.goto(rp(`/challenger/${CARD.id}`))
      await expect(page.getByTestId('accept')).toBeDisabled() // D15: a long draft is read in full first
      await page.getByTestId('ticket-read-full').click()
      await page.getByTestId('accept').click()
      await expect.poll(() => calls.issues).toBe(1)
    })

    test('Do it records the action and Undo takes it back', async ({ page }) => {
      const own = detail({ ...CARD, proposal_kind: 'own_action', action: 'queue_rewrite', action_note: 'plans/web-type-file', proposal_text: 'Queue the note for a rewrite.' })
      const calls = await stub(page, { [own.id]: own })
      await page.goto(rp(`/challenger/${own.id}`))
      await expect(page.getByTestId('accept')).toHaveText('Do it')
      await page.getByTestId('accept').click()
      await expect.poll(() => calls.accept).toEqual([own.id])
      const applied = detail({ ...own, state: 'applied', effect: { text: 'x', metric: 'S2', direction: 'down', size: 1, window_days: 7, applied_at: '2026-12-20T09:00:00Z', due_at: '2026-12-27T09:00:00Z', status: 'pending' } })
      await page.unrouteAll({ behavior: 'ignoreErrors' })
      await stub(page, { [own.id]: applied }, calls)
      await page.goto(rp(`/challenger/${own.id}`))
      await page.getByTestId('undo').click()
      await expect.poll(() => calls.undo).toEqual([own.id])
    })

    test('an owner card without a proposal has Agree and Dismiss…, and Agree answers it', async ({ page }) => {
      const owner = detail({ ...OWNER_CARD, proposal_kind: 'none', proposal_text: '' })
      const calls = await stub(page, { [owner.id]: owner })
      await page.goto(rp(`/challenger/${owner.id}`))
      await expect(page.getByTestId('accept')).toHaveText('Agree')
      await expect(page.getByTestId('dismiss-open')).toBeVisible()
      await page.getByTestId('accept').click()
      await expect.poll(() => calls.accept).toEqual([owner.id])
    })
  })
}
