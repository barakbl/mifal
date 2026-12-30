// Add repo dialog: the create, review, clone and progress flows (#1022, design 1014). It runs against the real server
// with its fake GitHub account (`MIFAL_FAKE=1`, server/src/mifal/github/account.py): real folders under the home folder,
// the real review, name check and create job. `page.route` only answers what that fake cannot hold (organisations, the
// account's repo list, a name that is taken, a job stuck on a failed push), with the shapes of the #1019 contract
// (docs/api/1019-add-repo-job/openapi.yaml, server/src/mifal/schemas/add_repo.py), typed against the web types.
// Each test saves screenshots at 360 and desktop, light and dark, and lists them in $MIFAL_SPEC_SHOTS_DIR/index.json.
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { expect, test, type APIRequestContext, type Page } from '@playwright/test'
import { addRepoSurface, browseTo } from './add-repo-helpers'
import type { AddJob, AddJobStep, AddJobStepId, GitHubOwners, GitHubRepoItem } from '../src/lib/api/types'

// a route handler that calls route.fetch() must not outlive the test ("route.fetch: Test ended")
test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: 'ignoreErrors' })
})

const SHOTS = process.env.MIFAL_SPEC_SHOTS_DIR || 'test-results/spec-shots'
const VIEWPORTS = [{ name: '360', width: 360, height: 780 }, { name: 'desktop', width: 1280, height: 800 }] as const
const THEMES = ['light', 'dark'] as const

/** The server only browses under the home folder, so the folders live in one directory there; removed after the run. */
const ROOT_NAME = 'mifal-e2e-add-repo'
const ROOT = path.join(os.homedir(), ROOT_NAME)

const OWNERS: GitHubOwners = { user: 'orenk', owners: ['orenk', 'harbor-tools', 'lighthouse-labs'] }
const repoItem = (full: string, over: Partial<GitHubRepoItem> = {}): GitHubRepoItem => ({
  full_name: full, owner: full.split('/')[0]!, name: full.split('/')[1]!, private: true, description: null, pushed_at: null,
  repo_id: null, already_added: false, ...over,
})
const GH_REPOS: GitHubRepoItem[] = [
  repoItem('orenk/budget-bot', { description: 'Telegram bot that sorts card spending into envelopes.', pushed_at: '2026-12-17T08:41:00Z', repo_id: 'budget-bot', already_added: true }),
  repoItem('harbor-tools/harbor-api', { description: 'Booking API for marina berths.', pushed_at: '2026-12-16T19:05:00Z' }),
  repoItem('lighthouse-labs/acme-portal', { description: 'Customer portal for the Acme pilot.', pushed_at: '2026-12-15T11:30:00Z' }),
  repoItem('harbor-tools/harbor-web', { private: false, description: 'Public site and berth map.', pushed_at: '2026-12-14T16:22:00Z' }),
  repoItem('orenk/dotfiles', { private: false, pushed_at: '2026-12-10T07:58:00Z' }),
]

type Status = AddJobStep['status']
const STEP_IDS: AddJobStepId[] = ['folder', 'git_init', 'starter_files', 'gh_repo_create', 'commit', 'push', 'add']
function jobWith(statuses: Status[], folder: string): AddJob {
  const failed = statuses.indexOf('failed')
  const status = failed >= 0 ? 'failed' : statuses.length === STEP_IDS.length && statuses.every((s) => s === 'done') ? 'done' : 'running'
  const error = "remote: Permission to orenk/new-idea.git denied to orenk.\nfatal: unable to access 'https://github.com/orenk/new-idea.git/': The requested URL returned error: 403"
  return {
    id: 'job-e2e', kind: 'create', folder, display: `~/${ROOT_NAME}/new-idea`, github: 'orenk/new-idea', visibility: 'private',
    steps: STEP_IDS.map((id, i) => ({ id, status: statuses[i] ?? 'pending', error: i === failed ? error : null })),
    status, repo_id: status === 'done' ? 'new-idea' : null, failed_step: failed >= 0 ? STEP_IDS[failed]! : null,
    error: failed >= 0 ? error : null, updated_at: '2026-12-18T14:02:00Z',
  }
}

const BASE_FILES: Record<string, string> = {
  'README.md': '# Recipes\n', 'package.json': '{"name":"recipes-site"}\n', 'pages/index.html': '<h1>Recipes</h1>\n',
  'assets/css/site.css': 'body { margin: 0 }\n', 'config/site.yaml': 'title: Recipes\n',
}
const SECRET_ENV = ['.env', 'STRIPE_SECRET_KEY=live\n'] as const
const SECRET_KEY = ['service-account-key.json', '{"private_key": "x"}\n'] as const

/** A fresh folder under ROOT: removed and written again, so a state that changed it (a .gitignore) starts clean. */
function seed(name: string, files: Record<string, string> = {}, big?: string) {
  const dir = path.join(ROOT, name)
  fs.rmSync(dir, { recursive: true, force: true })
  fs.mkdirSync(dir, { recursive: true })
  for (const [rel, text] of Object.entries(files)) {
    fs.mkdirSync(path.dirname(path.join(dir, rel)), { recursive: true })
    fs.writeFileSync(path.join(dir, rel), text)
  }
  if (big) {
    fs.mkdirSync(path.dirname(path.join(dir, big)), { recursive: true })
    fs.closeSync(fs.openSync(path.join(dir, big), 'w'))
    fs.truncateSync(path.join(dir, big), 214 * 1024 * 1024) // sparse: no disk used
  }
  return dir
}

interface Mocks {
  /** false: the fake account's own owner list (just its user) */
  owners?: false
  nameFree?: boolean
  repos?: GitHubRepoItem[] | 'pending'
  /** the job GET /api/add/jobs?folder= answers with, for a state the instant fake job never stays in */
  job?: AddJob
}

async function mock(page: Page, m: Mocks = {}) {
  if (m.owners !== false) await page.route('**/api/github/owners', (route) => route.fulfill({ json: OWNERS }))
  if (m.nameFree === false) {
    await page.route('**/api/github/name-free*', (route) => {
      const q = new URL(route.request().url()).searchParams
      return route.fulfill({ json: { owner: q.get('owner'), name: q.get('name'), free: false } })
    })
  }
  if (m.repos) {
    const repos = m.repos
    await page.route('**/api/github/repos*', (route) => (repos === 'pending' ? undefined : route.fulfill({ json: { query: '', repos } })))
  }
  const job = m.job
  if (job) {
    await page.route(/\/api\/add\/jobs\?folder=/, (route) => route.fulfill({ json: { jobs: [job] } }))
    await page.route('**/api/add/jobs/*/retry', (route) => route.fulfill({ status: 202, json: jobWith(['done', 'done', 'done', 'done', 'done', 'running'], job.folder) }))
    await page.route(/\/api\/add\/jobs$/, (route) => (route.request().method() === 'POST' ? route.fulfill({ status: 202, json: job }) : route.fallback()))
  }
}

async function setLastChoice(request: APIRequestContext, owner: string, visibility: 'private' | 'public') {
  const cur = (await (await request.get('/api/settings')).json()) as Record<string, unknown>
  const res = await request.put('/api/settings', { data: { ...cur, add_repo_owner: owner, add_repo_visibility: visibility } })
  expect(res.ok()).toBe(true)
}

function record(shot: { requirement: string; screen: string; state: string; viewport: string; theme: string; file: string }) {
  const index = path.join(SHOTS, 'index.json')
  const cur = fs.existsSync(index) ? (JSON.parse(fs.readFileSync(index, 'utf8')) as { shots: (typeof shot)[] }) : { shots: [] }
  cur.shots = [...cur.shots.filter((s) => s.file !== shot.file || s.requirement !== shot.requirement), shot]
  fs.mkdirSync(SHOTS, { recursive: true })
  fs.writeFileSync(index, JSON.stringify(cur, null, 1))
}

/** Reaches the state afresh at each viewport and theme (the dialog is a drawer at 360, so a resize would remount it), then takes the picture. */
async function shoot(page: Page, requirement: string, screen: string, state: string, reach: () => Promise<void>) {
  for (const v of VIEWPORTS) {
    for (const theme of THEMES) {
      await page.setViewportSize({ width: v.width, height: v.height })
      await page.emulateMedia({ colorScheme: theme })
      await page.goto('/')
      await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
      await page.getByTestId('overview-add-repo').click()
      await expect(addRepoSurface(page)).toBeVisible()
      await reach()
      // desktop: the step is the workspace's right panel, the columns stay on the left
      if (v.name === 'desktop') {
        await expect(page.getByTestId('folder-columns')).toBeVisible()
        await expect(page.getByTestId('step-panel')).toBeVisible()
      }
      await page.waitForFunction(() => document.getAnimations().every((a) => a.effect?.getComputedTiming().iterations === Infinity || a.playState === 'finished'))
      const file = `${screen}--${state}/${v.name}-${theme}.png`
      fs.mkdirSync(path.dirname(path.join(SHOTS, file)), { recursive: true })
      await page.screenshot({ path: path.join(SHOTS, file) })
      record({ requirement, screen, state, viewport: v.name, theme, file })
    }
  }
}

/** Type the folder's path, Browse… → enter the folder → press the create / clone button of its verdict. */
const openFolder = (page: Page, name: string, button: 'create-btn' | 'clone-btn' = 'create-btn') => async () => {
  await browseTo(page, `~/${ROOT_NAME}`)
  await page.locator(`[data-testid="folder-entry"][data-entry="${name}"]`).click()
  await page.getByTestId(button).click()
}

test.describe('add repo: create, review, clone, progress', () => {
  test.describe.configure({ mode: 'serial', timeout: 90_000 }) // the tests merge into one shots index.json and share the folders; each shot test repeats a flow 4 times
  test.skip(({ isMobile }) => isMobile, 'it resizes to 360 px itself')

  test.beforeAll(() => { fs.rmSync(ROOT, { recursive: true, force: true }); fs.mkdirSync(ROOT, { recursive: true }) })
  test.afterAll(() => { fs.rmSync(ROOT, { recursive: true, force: true }) })

  test('R17 new repo form: default (last used owner and visibility)', async ({ page, request }) => {
    await setLastChoice(request, 'harbor-tools', 'private')
    await mock(page)
    // specs run in parallel on one server: the kickoff spec's jobs write the "last used" owner as well, so answer it here
    await page.route('**/api/add/options', async (route) => {
      const res = await route.fetch()
      await route.fulfill({ response: res, json: { ...(await res.json()), owner: 'harbor-tools', visibility: 'private' } })
    })
    await shoot(page, 'R17', 'new-repo-form', 'default', async () => {
      seed('new-idea')
      await openFolder(page, 'new-idea')()
      await expect(page.getByTestId('name-free')).toContainText('harbor-tools/new-idea is free')
      await expect(page.getByTestId('owner-btn')).toContainText('harbor-tools')
      await expect(page.getByTestId('vis-private')).toHaveAttribute('aria-pressed', 'true')
    })
  })

  test('R18 new repo form: name taken on GitHub', async ({ page }) => {
    await mock(page, { nameFree: false })
    await shoot(page, 'R18', 'new-repo-form', 'name-taken-on-github', async () => {
      seed('new-idea')
      await openFolder(page, 'new-idea')()
      await expect(page.getByTestId('name-taken')).toContainText('already exists on GitHub')
      await expect(page.getByTestId('form-next')).toBeDisabled()
    })
  })

  test('R19 new repo form: org picker', async ({ page }) => {
    await mock(page)
    await shoot(page, 'R19', 'new-repo-form', 'org-picker', async () => {
      seed('new-idea')
      await openFolder(page, 'new-idea')()
      await expect(page.getByTestId('name-free')).toBeVisible()
      await page.getByTestId('owner-btn').click()
      await expect(page.getByTestId('owner-list')).toBeVisible()
      await expect(page.getByTestId('owner-lighthouse-labs')).toBeVisible()
    })
  })

  test('R20 new repo form: starter files open', async ({ page }) => {
    await mock(page)
    await shoot(page, 'R20', 'new-repo-form', 'starter-files-open', async () => {
      seed('new-idea')
      await openFolder(page, 'new-idea')()
      await expect(page.getByTestId('name-free')).toBeVisible()
      await page.getByTestId('starter-toggle').click()
      await page.getByTestId('sf-gitignore').selectOption('Node')
      await page.getByTestId('sf-license').selectOption('MIT')
      await expect(page.getByTestId('starter-files')).toBeVisible()
    })
  })

  test('R21 new repo form: public with secret-guard warning', async ({ page }) => {
    await mock(page)
    await shoot(page, 'R21', 'new-repo-form', 'public-with-secret-guard-warning', async () => {
      seed('recipes-site', BASE_FILES)
      await openFolder(page, 'recipes-site')()
      await expect(page.getByTestId('name-free')).toBeVisible()
      await page.getByTestId('vis-public').click()
      await expect(page.getByTestId('public-warning')).toContainText('secret guard')
    })
  })

  /** The folder with `files` (and a big file), the form, then Review files: the real review reads the folder. */
  const toReview = (page: Page, files: Record<string, string>, opts: { visibility?: 'public'; big?: string } = {}) => async () => {
    seed('recipes-site', files, opts.big)
    await openFolder(page, 'recipes-site')()
    await expect(page.getByTestId('name-free')).toBeVisible()
    if (opts.visibility === 'public') await page.getByTestId('vis-public').click()
    await page.getByTestId('form-next').click()
    await expect(page.getByTestId('file-list')).toBeVisible()
  }

  test('R22 review: clean', async ({ page }) => {
    await mock(page)
    await shoot(page, 'R22', 'review-and-secret-guard', 'clean', async () => {
      await toReview(page, BASE_FILES)()
      await expect(page.getByTestId('review-clean')).toBeVisible()
      await expect(page.getByTestId('push-btn')).toBeDisabled()
      await page.getByTestId('review-confirm').check()
      await expect(page.getByTestId('push-btn')).toBeEnabled()
    })
  })

  test('R23 review: flagged files', async ({ page }) => {
    await mock(page)
    await shoot(page, 'R23', 'review-and-secret-guard', 'flagged-files', async () => {
      await toReview(page, { ...BASE_FILES, [SECRET_ENV[0]]: SECRET_ENV[1], [SECRET_KEY[0]]: SECRET_KEY[1] })()
      await expect(page.getByTestId('review-flags')).toContainText('2 files look like a secret')
    })
  })

  test('R24 review: big file', async ({ page }) => {
    await mock(page)
    await shoot(page, 'R24', 'review-and-secret-guard', 'big-file', async () => {
      await toReview(page, BASE_FILES, { big: 'assets/video/intro-cut-final.mov' })()
      await expect(page.getByTestId('review-flags')).toContainText('over 100 MB')
      await page.getByTestId('review-confirm').check()
      await expect(page.getByTestId('push-btn')).toBeDisabled()
    })
  })

  test('R25 review: after adding to .gitignore', async ({ page }) => {
    await mock(page)
    await shoot(page, 'R25', 'review-and-secret-guard', 'after-adding-to-gitignore', async () => {
      await toReview(page, { ...BASE_FILES, [SECRET_ENV[0]]: SECRET_ENV[1], [SECRET_KEY[0]]: SECRET_KEY[1] })()
      await page.getByTestId('ignore-all').click()
      await expect(page.getByTestId('review-ignored')).toContainText('2 files added to .gitignore')
      expect(fs.readFileSync(path.join(ROOT, 'recipes-site', '.gitignore'), 'utf8')).toContain('.env')
    })
  })

  test('R26 review: public repo with stronger warning', async ({ page }) => {
    await mock(page)
    await shoot(page, 'R26', 'review-and-secret-guard', 'public-repo-with-stronger-warning', async () => {
      await toReview(page, { ...BASE_FILES, [SECRET_ENV[0]]: SECRET_ENV[1], [SECRET_KEY[0]]: SECRET_KEY[1] }, { visibility: 'public' })()
      await expect(page.getByTestId('public-strong')).toContainText('will be public')
    })
  })

  test('Back from the review keeps the form as it was typed', async ({ page }) => {
    await mock(page)
    await page.goto('/')
    await page.getByTestId('overview-add-repo').click()
    await toReview(page, BASE_FILES)()
    await page.getByTestId('review-back').click()
    await expect(page.getByTestId('repo-name')).toHaveValue('recipes-site')
  })

  const toClone = (page: Page) => async () => { seed('new-idea'); await openFolder(page, 'new-idea', 'clone-btn')() }

  test('R27 clone: list loading', async ({ page }) => {
    await mock(page, { repos: 'pending' })
    await shoot(page, 'R27', 'clone-from-github', 'list-loading', async () => {
      await toClone(page)()
      await expect(page.getByTestId('clone-loading')).toBeVisible()
    })
  })

  test('R28 clone: search results', async ({ page }) => {
    await mock(page, { repos: GH_REPOS })
    await shoot(page, 'R28', 'clone-from-github', 'search-results', async () => {
      await toClone(page)()
      await page.getByTestId('clone-q').fill('harbor')
      await expect(page.getByTestId('repo-option')).toHaveCount(2)
      await page.getByTestId('repo-option').first().click()
      await expect(page.getByTestId('clone-go')).toBeEnabled()
    })
  })

  test('R29 clone: no results', async ({ page }) => {
    await mock(page, { repos: GH_REPOS })
    await shoot(page, 'R29', 'clone-from-github', 'no-results', async () => {
      await toClone(page)()
      await page.getByTestId('clone-q').fill('zzzz')
      await expect(page.getByTestId('clone-empty')).toBeVisible()
    })
  })

  test('R30 clone: pasted URL', async ({ page }) => {
    await mock(page, { repos: GH_REPOS })
    await shoot(page, 'R30', 'clone-from-github', 'pasted-url', async () => {
      await toClone(page)()
      await page.getByTestId('clone-q').fill('https://github.com/harbor-tools/harbor-api.git')
      await expect(page.getByTestId('clone-recognised')).toContainText('harbor-tools/harbor-api')
    })
  })

  test('R31 clone: already added', async ({ page }) => {
    await mock(page, { repos: GH_REPOS })
    await shoot(page, 'R31', 'clone-from-github', 'already-added', async () => {
      await toClone(page)()
      await page.locator('[data-repo="orenk/budget-bot"]').click()
      await expect(page.getByTestId('clone-added')).toBeVisible()
      await expect(page.getByTestId('clone-go')).toBeDisabled()
    })
  })

  // The fake account finishes a job in a blink, so a step that is still running or failed is the contract's job, served by a route.
  // A job in flight for the folder: pressing "Create a new project" lands on its progress (R34).
  const progress = (page: Page, job: AddJob) => async () => {
    seed('new-idea')
    await openFolder(page, 'new-idea')()
    await expect(page.getByTestId('job-progress')).toHaveAttribute('data-state', job.status)
  }
  const folderOf = (name: string) => path.join(ROOT, name)

  test('R32 progress: running', async ({ page }) => {
    const job = jobWith(['done', 'done', 'done', 'running'], folderOf('new-idea'))
    await mock(page, { job })
    await shoot(page, 'R32', 'progress', 'running', progress(page, job))
  })

  test('R33 progress: failed step with Retry from here', async ({ page }) => {
    const job = jobWith(['done', 'done', 'done', 'done', 'done', 'failed'], folderOf('new-idea'))
    await mock(page, { job })
    await shoot(page, 'R33', 'progress', 'failed', async () => {
      await progress(page, job)()
      await expect(page.getByTestId('retry-btn')).toBeVisible()
      await expect(page.getByTestId('step-error')).not.toContainText(os.homedir())
    })
  })

  test('Retry from here asks the server to retry that job', async ({ page }) => {
    const job = jobWith(['done', 'done', 'done', 'done', 'done', 'failed'], folderOf('new-idea'))
    await mock(page, { job })
    await page.goto('/')
    await page.getByTestId('overview-add-repo').click()
    await progress(page, job)()
    const retried = page.waitForRequest((r) => r.method() === 'POST' && r.url().endsWith('/api/add/jobs/job-e2e/retry'))
    await page.getByTestId('retry-btn').click()
    await retried
  })

  test('R34 progress: picked up after reopening', async ({ page }) => {
    const job = jobWith(['done', 'done', 'done', 'done', 'done', 'running'], folderOf('new-idea'))
    await mock(page, { job })
    await shoot(page, 'R34', 'progress', 'resumed-after-reopening', async () => {
      await progress(page, job)()
      await expect(page.getByTestId('job-resumed')).toBeVisible()
    })
  })

  test('R35 progress: done', async ({ page }) => {
    const job = jobWith(STEP_IDS.map(() => 'done' as Status), folderOf('new-idea'))
    // a finished job is not "in flight": the form shows first, and the job comes when the form starts it
    await mock(page, { job })
    await shoot(page, 'R35', 'progress', 'done', async () => {
      seed('new-idea')
      await openFolder(page, 'new-idea')()
      await expect(page.getByTestId('name-free')).toBeVisible()
      await page.getByTestId('form-next').click()
      await expect(page.getByTestId('done-card')).toContainText('Added to mifal as ‘new-idea’')
    })
  })

  test('the create job runs for real on the fake account: progress, done, and the choice is remembered', async ({ page, request }) => {
    await mock(page, { owners: false })
    seed('launch-notes')
    await page.goto('/')
    await page.getByTestId('overview-add-repo').click()
    await openFolder(page, 'launch-notes')()
    await expect(page.getByTestId('name-free')).toBeVisible()
    await page.getByTestId('vis-public').click()
    await page.getByTestId('form-next').click()
    await expect(page.getByTestId('done-card')).toContainText('Added to mifal as ‘launch-notes’', { timeout: 60_000 })
    const options = await (await request.get('/api/add/options')).json()
    expect(options).toMatchObject({ owner: 'fake-user', visibility: 'public' })
    await request.delete('/api/repos/launch-notes') // the e2e home is shared with the other specs
  })
})
