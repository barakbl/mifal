// Add repo dialog: the create, review, clone and progress flows (#1022, design 1014). The job API is mocked with page.route,
// so every state is reached with fake data. Each test saves screenshots at 360 and desktop, light and dark, and lists them in
// $MIFAL_SPEC_SHOTS_DIR/index.json.
import fs from 'node:fs'
import path from 'node:path'
import { expect, test, type Page } from '@playwright/test'

const SHOTS = process.env.MIFAL_SPEC_SHOTS_DIR || 'test-results/spec-shots'
const VIEWPORTS = [{ name: '360', width: 360, height: 780 }, { name: 'desktop', width: 1280, height: 860 }] as const
const THEMES = ['light', 'dark'] as const

const HOME = '/Users/orenk'
const OWNERS = [
  { login: 'orenk', kind: 'user', name: 'Oren K.' },
  { login: 'harbor-tools', kind: 'org', name: 'Harbor Tools' },
  { login: 'lighthouse-labs', kind: 'org', name: 'Lighthouse Labs' },
]
const entry = (name: string) => ({ name, path: `${HOME}/dev/${name}`, display: `~/dev/${name}`, is_git: false, github: null, repo_id: null })
const verdictFor = (name: string, verdict: string) => ({
  path: `${HOME}/dev/${name}`, display: `~/dev/${name}`, verdict, is_git: verdict === 'git_no_remote', github: null, repo_id: null, repo_name: null, top: null,
})
const VERDICTS: Record<string, unknown> = {
  'new-idea': verdictFor('new-idea', 'empty'),
  'recipes-site': verdictFor('recipes-site', 'files_no_git'),
}
const listing = (display: string, p: string, entries: unknown[]) => ({
  path: p, display, parent: { path: HOME, display: '~' },
  breadcrumbs: [{ name: '~', path: HOME }, ...(display === '~' ? [] : [{ name: 'dev', path: `${HOME}/dev` }])],
  shortcuts: [{ label: 'Home', path: HOME, kind: 'home' }], entries, hidden_count: 0,
})

const f = (p: string, size = 1200, over: Record<string, unknown> = {}) => ({ path: p, size, flag: null, reason: null, ignored: false, ...over })
const SECRET_ENV = f('.env', 214, { flag: 'secret', reason: 'STRIPE_SECRET_KEY=sk_live_… looks like a live API key' })
const SECRET_KEY = f('config/firebase-adminsdk.json', 2310, { flag: 'secret', reason: 'Contains "private_key": a service account key' })
const BIG = f('assets/video/intro-cut-final.mov', 224395264, { flag: 'big', reason: '214 MB: GitHub refuses files over 100 MB' })
const BASE_FILES = [f('README.md', 2140), f('package.json', 1302), f('pages/index.html', 8120), f('assets/css/site.css', 14200), f('config/site.yaml', 640)]

const GH_REPOS = [
  { full_name: 'orenk/budget-bot', private: true, description: 'Telegram bot that sorts card spending into envelopes.', pushed_at: '2026-12-17T08:41:00Z', repo_id: 'budget-bot' },
  { full_name: 'harbor-tools/harbor-api', private: true, description: 'Booking API for marina berths.', pushed_at: '2026-12-16T19:05:00Z', repo_id: null },
  { full_name: 'lighthouse-labs/acme-portal', private: true, description: 'Customer portal for the Acme pilot.', pushed_at: '2026-12-15T11:30:00Z', repo_id: null },
  { full_name: 'harbor-tools/harbor-web', private: false, description: 'Public site and berth map.', pushed_at: '2026-12-14T16:22:00Z', repo_id: null },
  { full_name: 'orenk/dotfiles', private: false, description: null, pushed_at: '2026-12-10T07:58:00Z', repo_id: null },
]

type Status = 'pending' | 'running' | 'done' | 'failed'
const STEPS = [
  ['folder', 'Folder', '~/dev/new-idea'], ['git_init', 'git init', 'branch main'], ['starter', 'Starter files', 'README.md, .gitignore (Node), LICENSE (MIT)'],
  ['gh_create', 'gh repo create', 'orenk/new-idea · private'], ['commit', 'Commit', '"Initial commit" · 3 files'], ['push', 'Push', 'origin main'], ['add', 'Add to mifal', 'as new-idea'],
] as const
function jobWith(statuses: Status[]) {
  const state = statuses.includes('failed') ? 'failed' : statuses.every((s) => s === 'done') ? 'done' : 'running'
  return {
    path: `${HOME}/dev/new-idea`, display: '~/dev/new-idea', kind: 'create', name: 'new-idea', owner: 'orenk', visibility: 'private', state,
    started_at: '2026-12-18T14:02:00Z', repo_id: state === 'done' ? 'new-idea' : null,
    steps: STEPS.map(([key, label, detail], i) => ({
      key, label, detail, status: statuses[i] ?? 'pending', seconds: statuses[i] === 'done' ? 0.3 : null,
      error: statuses[i] === 'failed' ? "remote: Permission to orenk/new-idea.git denied to orenk.\nfatal: unable to access 'https://github.com/orenk/new-idea.git/': The requested URL returned error: 403" : null,
      next: statuses[i] === 'failed' ? 'Run gh auth refresh -s repo, then Retry from here. Nothing was deleted.' : null,
    })),
  }
}

interface Mocks {
  settings?: Record<string, unknown>
  nameFree?: boolean
  review?: unknown[]
  repos?: unknown[] | 'pending'
  job?: unknown
}

async function mock(page: Page, m: Mocks = {}) {
  await page.route('**/api/fs/browse*', (route) => {
    const p = new URL(route.request().url()).searchParams.get('path') ?? ''
    const inside = Object.values(VERDICTS).some((v) => (v as { path: string }).path === p)
    route.fulfill({ json: inside ? listing(`~/dev/${p.split('/').pop()}`, p, []) : listing('~/dev', `${HOME}/dev`, [entry('new-idea'), entry('recipes-site')]) })
  })
  await page.route('**/api/fs/verdict*', (route) => {
    const p = new URL(route.request().url()).searchParams.get('path') ?? ''
    route.fulfill({ json: VERDICTS[p.split('/').pop() ?? ''] ?? verdictFor('dev', 'empty') })
  })
  await page.route('**/api/fs/complete*', (route) => route.fulfill({ json: { prefix: '', entries: [] } }))
  await page.route('**/api/settings', async (route) => {
    if (route.request().method() !== 'GET') return route.continue()
    const res = await route.fetch()
    await route.fulfill({ json: { ...(await res.json()), add_repo_owner: 'orenk', add_repo_visibility: 'private', ...m.settings } })
  })
  await page.route('**/api/gh/owners', (route) => route.fulfill({ json: OWNERS }))
  await page.route('**/api/gh/name-check*', (route) => route.fulfill({ json: { valid: true, free: m.nameFree ?? true } }))
  await page.route('**/api/gh/repos*', (route) => (m.repos === 'pending' ? undefined : route.fulfill({ json: m.repos ?? GH_REPOS })))
  await page.route('**/api/fs/review*', (route) => route.fulfill({ json: { path: `${HOME}/dev/recipes-site`, files: m.review ?? BASE_FILES } }))
  await page.route('**/api/repo-jobs*', (route) => route.fulfill({ json: m.job ?? null }))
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
      await expect(page.getByTestId('add-repo-form')).toBeVisible()
      await reach()
      await page.waitForFunction(() => document.getAnimations().every((a) => a.effect?.getComputedTiming().iterations === Infinity || a.playState === 'finished'))
      const file = `${screen}--${state}/${v.name}-${theme}.png`
      fs.mkdirSync(path.dirname(path.join(SHOTS, file)), { recursive: true })
      await page.screenshot({ path: path.join(SHOTS, file) })
      record({ requirement, screen, state, viewport: v.name, theme, file })
    }
  }
}

/** Browse… → enter the folder → press the create / clone button of its verdict. */
const openFolder = (page: Page, name: string, button: 'create-btn' | 'clone-btn' = 'create-btn') => async () => {
  await page.getByTestId('add-repo-browse').click()
  await page.locator(`[data-testid="folder-entry"][data-entry="${name}"]`).click()
  await page.getByTestId(button).click()
}

test.describe('add repo: create, review, clone, progress', () => {
  test.describe.configure({ mode: 'serial' }) // the tests merge into one shots index.json
  test.skip(({ isMobile }) => isMobile, 'it resizes to 360 px itself')

  test('R17 new repo form: default (last used owner and visibility)', async ({ page }) => {
    await mock(page, { settings: { add_repo_owner: 'harbor-tools', add_repo_visibility: 'private' } })
    await shoot(page, 'R17', 'new-repo-form', 'default', async () => {
      await openFolder(page, 'new-idea')()
      await expect(page.getByTestId('name-free')).toContainText('harbor-tools/new-idea is free')
      await expect(page.getByTestId('owner-btn')).toContainText('harbor-tools')
      await expect(page.getByTestId('vis-private')).toHaveAttribute('aria-pressed', 'true')
    })
  })

  test('R18 new repo form: name taken on GitHub', async ({ page }) => {
    await mock(page, { nameFree: false })
    await shoot(page, 'R18', 'new-repo-form', 'name-taken-on-github', async () => {
      await openFolder(page, 'new-idea')()
      await expect(page.getByTestId('name-taken')).toContainText('already exists on GitHub')
      await expect(page.getByTestId('form-next')).toBeDisabled()
    })
  })

  test('R19 new repo form: org picker', async ({ page }) => {
    await mock(page)
    await shoot(page, 'R19', 'new-repo-form', 'org-picker', async () => {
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
      await openFolder(page, 'recipes-site')()
      await expect(page.getByTestId('name-free')).toBeVisible()
      await page.getByTestId('vis-public').click()
      await expect(page.getByTestId('public-warning')).toContainText('secret guard')
    })
  })

  const toReview = (page: Page, visibility: 'private' | 'public' = 'private') => async () => {
    await openFolder(page, 'recipes-site')()
    await expect(page.getByTestId('name-free')).toBeVisible()
    if (visibility === 'public') await page.getByTestId('vis-public').click()
    await page.getByTestId('form-next').click()
    await expect(page.getByTestId('file-list')).toBeVisible()
  }

  test('R22 review: clean', async ({ page }) => {
    await mock(page)
    await shoot(page, 'R22', 'review-and-secret-guard', 'clean', async () => {
      await toReview(page)()
      await expect(page.getByTestId('review-clean')).toBeVisible()
      await expect(page.getByTestId('push-btn')).toBeDisabled()
      await page.getByTestId('review-confirm').check()
      await expect(page.getByTestId('push-btn')).toBeEnabled()
    })
  })

  test('R23 review: flagged files', async ({ page }) => {
    await mock(page, { review: [...BASE_FILES, SECRET_ENV, SECRET_KEY] })
    await shoot(page, 'R23', 'review-and-secret-guard', 'flagged-files', async () => {
      await toReview(page)()
      await expect(page.getByTestId('review-flags')).toContainText('2 files look like a secret')
    })
  })

  test('R24 review: big file', async ({ page }) => {
    await mock(page, { review: [...BASE_FILES, BIG] })
    await shoot(page, 'R24', 'review-and-secret-guard', 'big-file', async () => {
      await toReview(page)()
      await expect(page.getByTestId('review-flags')).toContainText('over 100 MB')
    })
  })

  test('R25 review: after adding to .gitignore', async ({ page }) => {
    await mock(page, { review: [...BASE_FILES, { ...SECRET_ENV, ignored: true }, { ...SECRET_KEY, ignored: true }] })
    await shoot(page, 'R25', 'review-and-secret-guard', 'after-adding-to-gitignore', async () => {
      await toReview(page)()
      await expect(page.getByTestId('review-ignored')).toContainText('2 files added to .gitignore')
    })
  })

  test('R26 review: public repo with stronger warning', async ({ page }) => {
    await mock(page, { review: [...BASE_FILES, SECRET_ENV, SECRET_KEY] })
    await shoot(page, 'R26', 'review-and-secret-guard', 'public-repo-with-stronger-warning', async () => {
      await toReview(page, 'public')()
      await expect(page.getByTestId('public-strong')).toContainText('will be public')
    })
  })

  test('R27 clone: list loading', async ({ page }) => {
    await mock(page, { repos: 'pending' })
    await shoot(page, 'R27', 'clone-from-github', 'list-loading', async () => {
      await openFolder(page, 'new-idea', 'clone-btn')()
      await expect(page.getByTestId('clone-loading')).toBeVisible()
    })
  })

  test('R28 clone: search results', async ({ page }) => {
    await mock(page)
    await shoot(page, 'R28', 'clone-from-github', 'search-results', async () => {
      await openFolder(page, 'new-idea', 'clone-btn')()
      await page.getByTestId('clone-q').fill('harbor')
      await expect(page.getByTestId('repo-option')).toHaveCount(2)
      await page.getByTestId('repo-option').first().click()
      await expect(page.getByTestId('clone-go')).toBeEnabled()
    })
  })

  test('R29 clone: no results', async ({ page }) => {
    await mock(page)
    await shoot(page, 'R29', 'clone-from-github', 'no-results', async () => {
      await openFolder(page, 'new-idea', 'clone-btn')()
      await page.getByTestId('clone-q').fill('zzzz')
      await expect(page.getByTestId('clone-empty')).toBeVisible()
    })
  })

  test('R30 clone: pasted URL', async ({ page }) => {
    await mock(page)
    await shoot(page, 'R30', 'clone-from-github', 'pasted-url', async () => {
      await openFolder(page, 'new-idea', 'clone-btn')()
      await page.getByTestId('clone-q').fill('https://github.com/harbor-tools/harbor-api.git')
      await expect(page.getByTestId('clone-recognised')).toContainText('harbor-tools/harbor-api')
    })
  })

  test('R31 clone: already added', async ({ page }) => {
    await mock(page)
    await shoot(page, 'R31', 'clone-from-github', 'already-added', async () => {
      await openFolder(page, 'new-idea', 'clone-btn')()
      await page.locator('[data-repo="orenk/budget-bot"]').click()
      await expect(page.getByTestId('clone-added')).toBeVisible()
      await expect(page.getByTestId('clone-go')).toBeDisabled()
    })
  })

  // A job already in flight for the folder: pressing "Create a new project" lands on its progress (R34).
  const progress = (page: Page, statuses: Status[]) => async () => {
    await openFolder(page, 'new-idea')()
    await expect(page.getByTestId('job-progress')).toHaveAttribute('data-state', jobWith(statuses).state)
  }

  test('R32 progress: running', async ({ page }) => {
    await mock(page, { job: jobWith(['done', 'done', 'done', 'running']) })
    await shoot(page, 'R32', 'progress', 'running', progress(page, ['done', 'done', 'done', 'running']))
  })

  test('R33 progress: failed step with Retry from here', async ({ page }) => {
    const statuses: Status[] = ['done', 'done', 'done', 'done', 'done', 'failed']
    await mock(page, { job: jobWith(statuses) })
    await shoot(page, 'R33', 'progress', 'failed', async () => {
      await progress(page, statuses)()
      await expect(page.getByTestId('retry-btn')).toBeVisible()
      await expect(page.getByTestId('step-error')).not.toContainText('/Users')
    })
  })

  test('R34 progress: picked up after reopening', async ({ page }) => {
    const statuses: Status[] = ['done', 'done', 'done', 'done', 'done', 'running']
    await mock(page, { job: jobWith(statuses) })
    await shoot(page, 'R34', 'progress', 'resumed-after-reopening', async () => {
      await progress(page, statuses)()
      await expect(page.getByTestId('job-resumed')).toBeVisible()
    })
  })

  test('R35 progress: done', async ({ page }) => {
    const statuses: Status[] = ['done', 'done', 'done', 'done', 'done', 'done', 'done']
    // a finished job is not "in flight": the form shows first, and the job comes when the form starts it
    await mock(page, { job: jobWith(statuses) })
    await page.route('**/api/repo-jobs', (route) => route.request().method() === 'POST' ? route.fulfill({ json: jobWith(statuses) }) : route.fulfill({ json: jobWith(statuses) }))
    await shoot(page, 'R35', 'progress', 'done', async () => {
      await openFolder(page, 'new-idea')()
      await expect(page.getByTestId('new-repo-form')).toBeVisible()
      await expect(page.getByTestId('name-free')).toBeVisible()
      await page.getByTestId('form-next').click()
      await expect(page.getByTestId('done-card')).toContainText('Added to mifal as ‘new-idea’')
    })
  })
})
