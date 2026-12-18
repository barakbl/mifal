// Kickoff after a new empty project (#1023, design 1014): "What are you building?", the New ticket flow in the new
// repo, and run / Feature design / Backlog. It runs against the real server with its fake GitHub account (`MIFAL_FAKE=1`):
// the create job really runs and registers the repo, the planner chat and the design template are the server's own.
// `page.route` only hides the design template for the state where the server has none.
// Screenshots (360 and desktop, light and dark) go to $MIFAL_SPEC_SHOTS_DIR/<screen>--<state>/<viewport>-<theme>.png.
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { expect, test, type APIRequestContext, type Page } from '@playwright/test'
import { addRepoSurface, browseTo } from './add-repo-helpers'

const SHOTS = process.env.MIFAL_SPEC_SHOTS_DIR || 'test-results/spec-shots'
const VIEWPORTS = [{ name: '360', width: 360, height: 780 }, { name: 'desktop', width: 1280, height: 800 }] as const
const THEMES = ['light', 'dark'] as const
const ROOT_NAME = 'mifal-e2e-add-repo-kickoff'
const ROOT = path.join(os.homedir(), ROOT_NAME)
/** The fake account keeps a repo name taken for good, so every run makes a new one (`pantry-app-<run>-<n>`). */
const RUN = Date.now().toString(36)
let made = 0
let project = ''

function record(shot: { requirement: string; screen: string; state: string; viewport: string; theme: string; file: string }) {
  const index = path.join(SHOTS, 'index.json')
  const cur = fs.existsSync(index) ? (JSON.parse(fs.readFileSync(index, 'utf8')) as { shots: (typeof shot)[] }) : { shots: [] }
  cur.shots = [...cur.shots.filter((s) => s.file !== shot.file || s.requirement !== shot.requirement), shot]
  fs.mkdirSync(SHOTS, { recursive: true })
  fs.writeFileSync(index, JSON.stringify(cur, null, 1))
}

/** A new empty folder, created as a GitHub repo by the fake account's real job, up to the done card. */
async function reachDone(page: Page, request: APIRequestContext) {
  await request.delete(`/api/repos/${project}`) // the e2e home is shared: the repo of the last state goes
  project = `pantry-app-${RUN}-${++made}`
  fs.mkdirSync(path.join(ROOT, project), { recursive: true })
  await page.getByTestId('overview-add-repo').click()
  await expect(addRepoSurface(page)).toBeVisible()
  await browseTo(page, `~/${ROOT_NAME}`)
  await page.locator(`[data-testid="folder-entry"][data-entry="${project}"]`).click()
  await page.getByTestId('create-btn').click()
  await expect(page.getByTestId('name-free')).toBeVisible()
  await page.getByTestId('form-next').click()
  await expect(page.getByTestId('kickoff-btn')).toBeVisible({ timeout: 60_000 })
}

async function toPlanner(page: Page) {
  await page.getByTestId('kickoff-btn').click()
  await page.getByTestId('kickoff-text').fill('A pantry list that suggests recipes from what I have')
  await page.getByTestId('kickoff-plan').click()
  await expect(page.getByTestId('new-ticket-dialog')).toBeVisible()
  await expect(page.getByTestId('ticket-chat')).toBeVisible()
}

async function toChoices(page: Page) {
  await toPlanner(page)
  const formTab = page.getByRole('tab', { name: 'Ticket' }) // below lg the chat pane hides the form
  if (await formTab.isVisible()) await formTab.click()
  await page.getByTestId('ticket-title').fill('Pantry list with offline storage')
  await page.getByLabel('Acceptance criterion 1').fill('Spices can be added, edited and removed from the phone')
  await page.getByTestId('ticket-choose-board').click()
  await expect(page.getByTestId('kickoff-choices')).toBeVisible()
}

async function shoot(
  page: Page, request: APIRequestContext, requirement: string, screen: string, state: string, reach: () => Promise<void>,
) {
  for (const v of VIEWPORTS) {
    for (const theme of THEMES) {
      await page.setViewportSize({ width: v.width, height: v.height })
      await page.emulateMedia({ colorScheme: theme })
      await page.goto('/')
      await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
      await reachDone(page, request)
      await reach()
      await page.waitForFunction(() => document.getAnimations().every((a) => a.effect?.getComputedTiming().iterations === Infinity || a.playState === 'finished'))
      const file = `${screen}--${state}/${v.name}-${theme}.png`
      fs.mkdirSync(path.dirname(path.join(SHOTS, file)), { recursive: true })
      await page.screenshot({ path: path.join(SHOTS, file) })
      record({ requirement, screen, state, viewport: v.name, theme, file })
    }
  }
}

test.describe('add repo: kickoff after a new empty project', () => {
  test.describe.configure({ mode: 'serial' }) // one shots index.json and one shared folder
  test.skip(({ isMobile }) => isMobile, 'it resizes to 360 px itself')
  test.setTimeout(240_000)

  test.beforeAll(() => { fs.rmSync(ROOT, { recursive: true, force: true }); fs.mkdirSync(ROOT, { recursive: true }) })
  test.afterAll(() => { fs.rmSync(ROOT, { recursive: true, force: true }) })
  test.afterEach(async ({ request }) => { await request.delete(`/api/repos/${project}`) })

  test('R36 kickoff: What are you building? prompt', async ({ page, request }) => {
    await shoot(page, request, 'R36', 'kickoff', 'what-are-you-building-prompt', async () => {
      await page.getByTestId('kickoff-btn').click()
      await expect(page.getByRole('heading', { name: 'What are you building?' })).toBeVisible()
      await expect(page.getByTestId('kickoff-plan')).toBeDisabled()
      // desktop: the prompt is the workspace's right panel, the columns stay on the left
      if ((page.viewportSize()?.width ?? 0) >= 768) {
        await expect(page.getByTestId('folder-columns')).toBeVisible()
        await expect(page.getByTestId('step-panel')).toBeVisible()
      }
    })
  })

  test('R37 kickoff: New ticket flow opens in the new repo with planner chat and Grill me', async ({ page, request }) => {
    await shoot(page, request, 'R37', 'kickoff', 'new-ticket-flow', async () => {
      await toPlanner(page)
      await expect(page.getByTestId('ticket-chat').getByText('A pantry list that suggests recipes from what I have')).toBeVisible()
      await expect(page.getByRole('button', { name: /^Grill me/ }).or(page.getByRole('button', { name: /Skills|Grill/ })).first()).toBeVisible()
    })
  })

  test('R38 kickoff: run / design / backlog choice', async ({ page, request }) => {
    await shoot(page, request, 'R38', 'kickoff', 'run-design-backlog-choice', async () => {
      await toChoices(page)
      await expect(page.getByTestId('kickoff-choice-run')).toBeChecked()
      await expect(page.getByTestId('kickoff-choice-design')).toBeVisible()
      await expect(page.getByTestId('kickoff-choice-backlog')).toBeVisible()
    })
  })

  test('R38 kickoff: Feature design hidden when the server has no design template', async ({ page, request }) => {
    await page.route('**/api/workflow-templates*', (route) => route.fulfill({ json: [] }))
    await shoot(page, request, 'R38', 'kickoff', 'design-hidden', async () => {
      await toChoices(page)
      await expect(page.getByTestId('kickoff-choice-design')).toHaveCount(0)
    })
  })

  test('Leave it in Backlog saves the ticket and lands in the new repo', async ({ page, request }) => {
    await page.goto('/')
    await reachDone(page, request)
    await toChoices(page)
    await page.getByTestId('kickoff-choice-backlog').check()
    await page.getByTestId('kickoff-save').click()
    await expect(page).toHaveURL(new RegExp(`/r/${project}`))
  })
})
