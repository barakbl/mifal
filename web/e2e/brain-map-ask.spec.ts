// Ask about this note (#874, design 867): a read-only chat in the Brain Map side panel with the cost of each answer,
// chats kept per note, and "Propose fix" sending a proposal to the pending diff. The APIs answer from stubs; the
// server side is covered by server/tests/test_brain_ask.py.
// Screenshots (360 and desktop, light and dark) go to $MIFAL_SPEC_SHOTS_DIR/<screen>--<state>/<viewport>-<theme>.png.
import fs from 'node:fs'
import path from 'node:path'
import { expect, test, type Page } from '@playwright/test'
import { noHorizontalScroll, rp } from './helpers'

const SHOTS = process.env.MIFAL_SPEC_SHOTS_DIR || 'test-results/spec-shots'
const VIEWPORTS = [{ name: '360', width: 360, height: 780 }, { name: 'desktop', width: 1280, height: 860 }] as const
const THEMES = ['light', 'dark'] as const
const REPO = 'acme/app'
const SCREEN = 'ask-about-this-note'
const ID = `repos/${REPO}/gotchas/uv-sync`

const NOTE = {
  id: ID, path: `${ID}.md`, title: 'uv sync needs the lockfile', type: 'gotcha', kind: 'convention', cluster: 'gotcha', is_hub: false, is_topic: false, repos: [REPO],
  sources: ['run-212', 'run-240'], verified: '2026-11-20', updated: '2026-11-20', last_confirmed: '2026-12-01', confirmed_commit: 'a1b2c3d', recheck_pending: false, team: false,
  summary: 'Run uv sync before the tests.', backlinks: 2, stale: false, shown: 14, inlined: 2, opened: 9, cited: 4, last_used: '2026-12-10T10:00:00Z', orphan: false, obsidian_url: 'obsidian://open?path=x',
}
const MAP = { repo: REPO, notes: [NOTE], links: [], positions: {} }
const BODY = '# uv sync needs the lockfile\n\nRun `uv sync --locked` before the tests.\n\n## Why\n\n- the lockfile drifts'
const DETAIL = {
  note: NOTE, body_md: BODY, why: 'Three runs failed on a fresh checkout.', solves: 'The right packages first time.', trigger: 'failure', evidence: ['server/pyproject.toml'], runs: 3,
  paths: ['server/pyproject.toml', 'server/uv.lock'], pending: null, uses: [], history: [], log: [], rechecks: [], links_out: [], links_in: [], broken: [], together: [], same_source: [], same_paths: [],
}
const msg = (role: 'user' | 'assistant', content: string, over: Record<string, unknown> = {}) => ({ role, content, cost_usd: role === 'assistant' ? 0.04 : null, proposal: null, proposed: false, at: '2026-12-10T10:00:00Z', ...over })
const PROPOSAL = { body_md: '# uv sync needs the lockfile\n\nRun `uv sync --locked` before the tests.\nIt fails when `uv.lock` is stale.\n\n## Why\n\n- the lockfile drifts', why: 'The note does not say what happens with a stale lockfile.' }
const chat = (messages: unknown[]) => ({ note_id: ID, messages, total_cost_usd: messages.reduce<number>((a, m) => a + ((m as { cost_usd: number | null }).cost_usd ?? 0), 0) })

type Mode = 'empty' | 'answered' | 'proposal' | 'hold' | 'fail-once'

async function stub(page: Page, mode: Mode) {
  const calls: string[] = []
  let release: () => void = () => undefined
  const held = new Promise<void>((r) => { release = r })
  let messages: ReturnType<typeof msg>[] = mode === 'answered' ? [msg('user', 'Is this still true on main?'), msg('assistant', 'Yes. `server/pyproject.toml` still pins the dependencies and **uv.lock** is current.')]
    : mode === 'proposal' ? [msg('user', 'Is the note complete?'), msg('assistant', 'Mostly. It does not say what happens when the lockfile is stale.', { proposal: PROPOSAL })] : []
  let failed = false
  await page.route('**/brain/map', (route) => route.fulfill({ json: MAP }))
  await page.route('**/brain/notes/**', async (route) => {
    const req = route.request()
    const url = new URL(req.url()).pathname.replace(/^.*\/brain\//, '')
    calls.push(`${req.method()} ${url}`)
    if (url.endsWith('/ask/propose')) {
      messages = messages.map((m) => (m.proposal ? { ...m, proposed: true } : m))
      return route.fulfill({ status: 202, json: chat(messages) })
    }
    if (url.endsWith('/ask')) {
      if (req.method() === 'GET') return route.fulfill({ json: chat(messages) })
      const q = (req.postDataJSON() as { question: string }).question
      if (mode === 'hold') await held
      if (mode === 'fail-once' && !failed) { failed = true; return route.fulfill({ status: 502, json: { detail: 'The assistant could not answer: the agent timed out', reason: 'ask_failed' } }) }
      messages = [...messages, msg('user', q), msg('assistant', 'The note still matches the code it cites.')]
      return route.fulfill({ json: chat(messages) })
    }
    return route.fulfill({ json: DETAIL })
  })
  return { calls, release }
}

const open = (page: Page) => page.goto(rp(`/knowledge?view=map&note=${encodeURIComponent(ID)}`))
const panel = (page: Page) => page.getByTestId('note-panel')
const ask = (page: Page) => page.getByTestId('note-ask')
async function openAsk(page: Page) {
  await open(page)
  await panel(page).getByRole('button', { name: /ask about this note/i }).click()
  await expect(ask(page)).toBeVisible()
}

function record(shot: { requirement: string; screen: string; state: string; viewport: string; theme: string; file: string }) {
  const index = path.join(SHOTS, 'index.json')
  const cur = fs.existsSync(index) ? (JSON.parse(fs.readFileSync(index, 'utf8')) as { shots: (typeof shot)[] }) : { shots: [] }
  cur.shots = [...cur.shots.filter((s) => s.file !== shot.file || s.requirement !== shot.requirement), shot]
  fs.writeFileSync(index, JSON.stringify(cur, null, 1))
}

async function shoot(page: Page, requirement: string, state: string, ready: () => Promise<void>) {
  for (const v of VIEWPORTS) {
    for (const theme of THEMES) {
      await page.setViewportSize({ width: v.width, height: v.height })
      await page.emulateMedia({ colorScheme: theme })
      await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
      await ready()
      expect(await noHorizontalScroll(page)).toBe(true)
      await page.waitForFunction(() => document.getAnimations().every((a) => a.effect?.getComputedTiming().iterations === Infinity || a.playState === 'finished'))
      const file = `${SCREEN}--${state}/${v.name}-${theme}.png`
      fs.mkdirSync(path.dirname(path.join(SHOTS, file)), { recursive: true })
      await page.screenshot({ path: path.join(SHOTS, file) })
      record({ requirement, screen: SCREEN, state, viewport: v.name, theme, file })
    }
  }
}

test.describe('ask about this note', () => {
  test.describe.configure({ mode: 'serial' }) // the tests merge into one shots index.json
  test.skip(({ isMobile }) => isMobile, 'it resizes to 360 px itself')

  test('R32 empty: what the agent has and three suggestions', async ({ page }) => {
    await stub(page, 'empty')
    await openAsk(page)
    const empty = ask(page).getByTestId('ask-empty')
    await expect(empty).toContainText('2 source runs')
    await expect(empty).toContainText('2 code files')
    await expect(empty.getByRole('button')).toHaveCount(3)
    await expect(ask(page).getByTestId('ask-foot')).toHaveText('Each answer shows its cost')
    await shoot(page, 'R32', 'empty', async () => { await expect(empty).toBeVisible() })
  })

  test('R33 asking: the question, a typing bubble and a disabled input', async ({ page }) => {
    const s = await stub(page, 'hold')
    await openAsk(page)
    await ask(page).getByLabel('Your question').fill('Which runs relied on it?')
    await ask(page).getByLabel('Your question').press('Enter')
    await expect(ask(page).getByTestId('ask-typing')).toBeVisible()
    await expect(ask(page).getByTestId('ask-user')).toHaveText('Which runs relied on it?')
    await expect(ask(page).getByLabel('Your question')).toBeDisabled()
    await shoot(page, 'R33', 'asking', async () => { await expect(ask(page).getByTestId('ask-typing')).toBeVisible() })
    s.release()
    await expect(ask(page).getByTestId('ask-answer')).toBeVisible()
  })

  test('R34 answered: the answer with its cost, kept per note after a reload', async ({ page }) => {
    const s = await stub(page, 'answered')
    await openAsk(page)
    await expect(ask(page).getByTestId('ask-answer')).toContainText('uv.lock')
    await expect(ask(page).getByTestId('ask-cost')).toHaveText('Answer cost $0.04')
    await expect(ask(page).getByTestId('ask-foot')).toHaveText('This chat so far: $0.04')
    await shoot(page, 'R34', 'answered', async () => { await expect(ask(page).getByTestId('ask-cost')).toBeVisible() })
    await page.reload()
    await panel(page).getByRole('button', { name: /ask about this note/i }).click()
    await expect(ask(page).getByTestId('ask-user')).toHaveText('Is this still true on main?')
    expect(s.calls.filter((c) => c.startsWith('POST'))).toEqual([])
  })

  test('R35 Propose fix goes to the pending diff', async ({ page }) => {
    const s = await stub(page, 'proposal')
    await openAsk(page)
    const card = ask(page).getByTestId('ask-proposal')
    await expect(card).toContainText('does not say what happens with a stale lockfile')
    await expect(card).toContainText('+It fails when `uv.lock` is stale.')
    await shoot(page, 'R35', 'propose-fix-offered', async () => { await expect(card.getByRole('button', { name: /propose fix/i })).toBeVisible() })
    await card.getByRole('button', { name: /propose fix/i }).click()
    await expect(card.getByTestId('ask-proposed')).toContainText('Sent to the pending diff')
    expect(s.calls.filter((c) => c.startsWith('POST'))).toEqual([`POST notes/${ID}/ask/propose`])
    await shoot(page, 'R35', 'sent-to-the-pending-diff', async () => { await expect(card.getByTestId('ask-proposed')).toBeVisible() })
  })

  test('R36 error: the message with Retry, then a good answer', async ({ page }) => {
    await stub(page, 'fail-once')
    await openAsk(page)
    await ask(page).getByLabel('Your question').fill('Is this still true on main?')
    await ask(page).getByRole('button', { name: 'Send' }).click()
    const err = ask(page).getByRole('alert')
    await expect(err).toContainText('the agent timed out')
    await shoot(page, 'R36', 'error', async () => { await expect(err).toBeVisible() })
    await err.getByRole('button', { name: /retry/i }).click()
    await expect(ask(page).getByTestId('ask-answer')).toContainText('still matches')
    await expect(ask(page).getByRole('alert')).toHaveCount(0)
  })
})
