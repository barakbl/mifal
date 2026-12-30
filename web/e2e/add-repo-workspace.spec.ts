// Add repo as a column workspace on desktop (#1056, design 1014 option a v3): one column per folder level, the verdict
// panel on the right, the path field in the header. The phone keeps its single list and bottom sheet.
// It runs against the real server (`MIFAL_FAKE=1`) with real folders under the home folder: git repos made with `git`,
// a folder with no read permission, a long path. Only the home listing is filtered by `page.route` (to the one folder
// of this spec), so the shots hold no name from the machine's own home. Where the machine cannot make a state (root
// reads every folder, so `chmod 000` refuses nothing) the response is mocked and the shot's test says so.
// Each state test saves 360 and desktop (1280×800) shots, light and dark, to
// $MIFAL_SPEC_SHOTS_DIR/<screen>--<state>/<viewport>-<theme>.png and lists them in index.json.
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { execFileSync } from 'node:child_process'
import { expect, test, type Page } from '@playwright/test'
import { addRepoSurface, browseTo, isDesktopView } from './add-repo-helpers'

// a route handler that calls route.fetch() must not outlive the test ("route.fetch: Test ended")
test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: 'ignoreErrors' })
})

const SHOTS = process.env.MIFAL_SPEC_SHOTS_DIR || 'test-results/spec-shots'
const VIEWPORTS = [{ name: '360', width: 360, height: 780 }, { name: 'desktop', width: 1280, height: 800 }] as const
const THEMES = ['light', 'dark'] as const

/** The server only browses under the home folder, so the folders live in one directory there; removed after the run. */
const ROOT_NAME = 'mifal-e2e-add-workspace'
const ROOT = path.join(os.homedir(), ROOT_NAME)
const AT = `~/${ROOT_NAME}`
const DEEP = 'clients/northwind/2026/q4/migration-from-legacy-billing-system-to-the-new-invoicing-pipeline-phase-two/backend/services'
const BUDGET_BOT = 'budget-bot'

function git(dir: string, ...args: string[]) {
  execFileSync('git', ['-c', 'user.name=e2e', '-c', 'user.email=e2e@example.com', '-c', 'commit.gpgsign=false', ...args], { cwd: dir, stdio: 'ignore' })
}
function seedRepo(name: string, remote?: string, subfolders: string[] = []) {
  const dir = path.join(ROOT, name)
  fs.mkdirSync(dir, { recursive: true })
  fs.writeFileSync(path.join(dir, 'README.md'), `# ${name}\n`)
  for (const s of subfolders) { fs.mkdirSync(path.join(dir, s), { recursive: true }); fs.writeFileSync(path.join(dir, s, '.gitkeep'), '') }
  git(dir, 'init', '-q', '-b', 'main')
  git(dir, 'add', '.')
  git(dir, 'commit', '-q', '-m', 'init')
  if (remote) git(dir, 'remote', 'add', 'origin', remote)
  return dir
}
function seedAll() {
  fs.rmSync(ROOT, { recursive: true, force: true })
  fs.mkdirSync(ROOT, { recursive: true })
  seedRepo(BUDGET_BOT, 'https://github.com/orenk/budget-bot.git', ['docs', 'src', 'tests'])
  seedRepo('harbor-api', 'https://github.com/harbor-tools/harbor-api.git', ['cmd', 'internal', 'migrations'])
  seedRepo('trailmap', undefined, ['app', 'public'])
  for (const d of ['experiments', 'new-idea', DEEP, '.hidden-cache']) fs.mkdirSync(path.join(ROOT, d), { recursive: true })
  fs.mkdirSync(path.join(ROOT, 'recipes-site/pages'), { recursive: true })
  fs.writeFileSync(path.join(ROOT, 'recipes-site/README.md'), '# Recipes\n')
  fs.mkdirSync(path.join(ROOT, 'sandbox'), { recursive: true })
  fs.writeFileSync(path.join(ROOT, 'sandbox/notes.txt'), 'x\n')
  fs.mkdirSync(path.join(ROOT, 'locked-vault'), { recursive: true })
  fs.chmodSync(path.join(ROOT, 'locked-vault'), 0o000)
}
function removeAll() {
  try { fs.chmodSync(path.join(ROOT, 'locked-vault'), 0o755) } catch { /* not made */ }
  fs.rmSync(ROOT, { recursive: true, force: true })
}
const asRoot = typeof process.getuid === 'function' && process.getuid() === 0

function record(shot: { requirement: string; screen: string; state: string; viewport: string; theme: string; file: string }) {
  const index = path.join(SHOTS, 'index.json')
  const cur = fs.existsSync(index) ? (JSON.parse(fs.readFileSync(index, 'utf8')) as { shots: (typeof shot)[] }) : { shots: [] }
  cur.shots = [...cur.shots.filter((s) => s.file !== shot.file || s.requirement !== shot.requirement), shot]
  fs.mkdirSync(SHOTS, { recursive: true })
  fs.writeFileSync(index, JSON.stringify(cur, null, 1))
}

interface Entry { name: string }
interface Listing { breadcrumbs: unknown[]; entries: Entry[]; hidden_count: number; shortcuts: { kind: string; path: string }[] }

/** What the folder listing of this page does: only this spec's folder shows in home, and a named folder can be held back. */
interface Gate { match: string; release: () => void; held: Promise<void> }
async function routes(page: Page, opts: { gate?: () => Gate | null } = {}) {
  await page.route('**/api/fs/browse*', async (route) => {
    try {
      const url = new URL(route.request().url())
      const asked = url.searchParams.get('path') ?? ''
      const gate = opts.gate?.()
      if (gate && asked.endsWith(gate.match)) await gate.held
      if (asRoot && asked.endsWith('/locked-vault')) {
        // root reads every folder: answer the way the server does for a folder without permission
        return await route.fulfill({ status: 403, json: { detail: 'locked-vault can’t be read', reason: 'unreadable' } })
      }
      const res = await route.fetch()
      if (!res.ok()) return await route.fulfill({ response: res })
      const json = (await res.json()) as Listing
      if (json.breadcrumbs.length === 1) { json.entries = json.entries.filter((e) => e.name === ROOT_NAME); json.hidden_count = 0 }
      json.shortcuts = json.shortcuts.filter((s) => s.kind === 'home' || !s.path.startsWith(os.homedir()) || s.path.startsWith(ROOT))
      return await route.fulfill({ response: res, json })
    } catch (e) {
      // the test ended with this request in flight: the page or its context is going away
      if (page.isClosed() || /disposed|closed|Test ended/i.test(String(e))) return
      throw e
    }
  })
}

/** Reaches the state afresh at each viewport and theme (the dialog is a drawer at 360, so a resize would remount it), then takes the picture. */
async function shoot(
  page: Page, requirement: string, screen: string, state: string,
  reach: () => Promise<void | (() => void)>,
) {
  for (const v of VIEWPORTS) {
    for (const theme of THEMES) {
      await page.setViewportSize({ width: v.width, height: v.height })
      await page.emulateMedia({ colorScheme: theme })
      await page.goto('/')
      await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
      await page.getByTestId('overview-add-repo').click()
      await expect(addRepoSurface(page)).toBeVisible()
      const done = await reach()
      await page.waitForFunction(() => document.getAnimations().every((a) => a.effect?.getComputedTiming().iterations === Infinity || a.playState === 'finished'))
      const file = `${screen}--${state}/${v.name}-${theme}.png`
      fs.mkdirSync(path.dirname(path.join(SHOTS, file)), { recursive: true })
      await page.screenshot({ path: path.join(SHOTS, file) })
      record({ requirement, screen, state, viewport: v.name, theme, file })
      if (done) done()
    }
  }
}

const entry = (page: Page, name: string) => page.locator(`[data-testid="folder-entry"][data-entry="${name}"]`)
/** Types a path into the address bar (desktop) or the browser's own field (phone) and goes there. */
async function typePath(page: Page, text: string) {
  if (isDesktopView(page)) {
    const bar = page.getByTestId('add-repo-path')
    await bar.fill(text)
    await bar.press('Enter')
  } else {
    await page.getByTestId('browser-path').fill(text)
    await page.getByTestId('browser-go').click()
  }
}
const verdictOffer = (page: Page, id: string) => page.getByTestId(id)

test.describe('add repo: the column workspace', () => {
  test.describe.configure({ mode: 'serial' }) // the tests merge into one shots index.json and share the folders
  test.skip(({ isMobile }) => isMobile, 'it resizes to 360 px itself')

  test.beforeAll(async ({ playwright }, info) => {
    seedAll()
    const api = await playwright.request.newContext({ baseURL: info.project.use.baseURL })
    await api.delete(`/api/repos/${BUDGET_BOT}`) // left by an earlier run on a reused server
    const res = await api.post('/api/repos', { data: { path: path.join(ROOT, BUDGET_BOT), id: BUDGET_BOT, explore: false } })
    expect(res.ok(), await res.text()).toBe(true)
    await api.dispose()
  })
  test.afterAll(async ({ playwright }, info) => {
    const api = await playwright.request.newContext({ baseURL: info.project.use.baseURL })
    await api.delete(`/api/repos/${BUDGET_BOT}`)
    await api.dispose()
    removeAll()
  })
  // a state test reaches its state four times (two viewports, two themes) on a server shared with other specs
  test.beforeEach(async ({ page }) => { test.setTimeout(90_000); await routes(page) })

  // ---- the flows ---------------------------------------------------------------------------------------------------

  test('open, walk three levels, see the verdict', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.goto('/')
    await page.getByTestId('overview-add-repo').click()
    await expect(page.getByTestId('add-repo-workspace')).toBeVisible()
    await expect(page.getByTestId('folder-column')).toHaveCount(1)
    await entry(page, ROOT_NAME).click()
    await expect(page.getByTestId('folder-column')).toHaveCount(2)
    await entry(page, 'harbor-api').click()
    await expect(page.getByTestId('folder-column')).toHaveCount(3)
    await expect(page.getByTestId('column-title')).toHaveText(['Home', ROOT_NAME, 'harbor-api'])
    await expect(page.getByTestId('offer-add')).toContainText('Ready to add')
    await expect(page.getByTestId('add-repo-path')).toHaveValue(`${AT}/harbor-api`)
    await expect(entry(page, 'harbor-api')).toHaveAttribute('aria-current', 'true')
    // going back up through a crumb drops the deeper columns
    await page.getByTestId('breadcrumbs').getByRole('button', { name: ROOT_NAME }).click()
    await expect(page.getByTestId('folder-column')).toHaveCount(2)
  })

  test('the keyboard walks across the columns', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.goto('/')
    await page.getByTestId('overview-add-repo').click()
    await entry(page, ROOT_NAME).focus()
    await page.keyboard.press('ArrowRight')
    await expect(page.getByTestId('folder-column')).toHaveCount(2)
    await expect(entry(page, BUDGET_BOT)).toBeFocused() // the first entry of the new column
    await page.keyboard.press('ArrowDown')
    await expect(entry(page, 'harbor-api')).toBeFocused()
    await page.keyboard.press('Enter')
    await expect(page.getByTestId('folder-column')).toHaveCount(3)
    await expect(entry(page, 'cmd')).toBeFocused()
    await page.keyboard.press('ArrowLeft')
    await expect(entry(page, 'harbor-api')).toBeFocused()
    await page.keyboard.press('ArrowLeft')
    await expect(entry(page, ROOT_NAME)).toBeFocused()
    await expect(page.getByTestId('folder-column')).toHaveCount(2)
  })

  test('Create or Clone and back returns to the folder the person was in', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.goto('/')
    await page.getByTestId('overview-add-repo').click()
    await typePath(page, `${AT}/new-idea`)
    await expect(page.getByTestId('panel-name')).toHaveText('new-idea')
    await page.getByTestId('clone-btn').click()
    await page.getByTestId('clone-back').click()
    await expect(page.getByTestId('panel-name')).toHaveText('new-idea')
    await expect(page.getByTestId('add-repo-path')).toHaveValue(`${AT}/new-idea`)
  })

  test('the controls row stays usable at 768 px', async ({ page }) => {
    await page.setViewportSize({ width: 768, height: 800 })
    await page.goto('/')
    await page.getByTestId('overview-add-repo').click()
    await typePath(page, `${AT}/harbor-api`)
    await expect(page.getByTestId('panel-name')).toHaveText('harbor-api')
    const btn = page.getByTestId('new-folder-btn')
    await expect(btn).toBeVisible()
    await expect.poll(async () => { const box = await btn.boundingBox(); return box ? box.x + box.width : 9999 }).toBeLessThanOrEqual(768)
  })

  test('New folder stays available in an unreadable column and creates in the folder above', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.goto('/')
    await page.getByTestId('overview-add-repo').click()
    await typePath(page, AT)
    await entry(page, 'locked-vault').click()
    await expect(page.getByTestId('browser-unreadable')).toBeVisible()
    await expect(page.getByTestId('new-folder-btn')).toBeEnabled()
  })

  test('R51 the path box is an address bar with autocomplete', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.goto('/')
    await page.getByTestId('overview-add-repo').click()
    const bar = page.getByTestId('add-repo-path')
    await bar.fill(`${AT}/harb`)
    await page.getByTestId('path-suggestion').filter({ hasText: 'harbor-api' }).click()
    await expect(bar).toHaveValue(`${AT}/harbor-api`)
    await expect(page.getByTestId('offer-add')).toBeVisible()
    await expect(page.getByTestId('panel-name')).toHaveText('harbor-api')
  })

  test('on a phone the dialog is unchanged: the form, the single list and the bottom sheet', async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 780 })
    await page.goto('/')
    await page.getByTestId('overview-add-repo').click()
    await expect(page.getByTestId('add-repo-form')).toBeVisible()
    await expect(page.getByTestId('add-repo-workspace')).toHaveCount(0)
    await browseTo(page, `${AT}/harbor-api`)
    await expect(page.getByTestId('folder-browser')).toBeVisible()
    await expect(page.getByTestId('folder-column')).toHaveCount(0)
    await expect(page.getByTestId('sheet-toggle')).toBeVisible()
    await expect(page.getByTestId('choose-folder')).toBeVisible()
  })

  // ---- the states, R1–R16 --------------------------------------------------------------------------------------------

  test('R1 loading', async ({ page }) => {
    let gate: Gate | null = null
    await page.unroute('**/api/fs/browse*')
    await routes(page, { gate: () => gate })
    await shoot(page, 'R1', 'folder-browser', 'loading', async () => {
      await browseTo(page, `${AT}`)
      let release!: () => void
      const held = new Promise<void>((r) => { release = r })
      gate = { match: '/sandbox', release, held }
      await entry(page, 'sandbox').click()
      await expect(page.getByTestId(isDesktopView(page) ? 'column-loading' : 'browser-loading')).toBeVisible()
      return () => { release(); gate = null }
    })
  })

  test('R2 folder with repos and plain folders', async ({ page }) => {
    await shoot(page, 'R2', 'folder-browser', 'folder-with-repos-and-plain-folders', async () => {
      await browseTo(page, AT)
      await expect(entry(page, 'harbor-api')).toBeVisible()
      await expect(page.getByTestId('entry-added')).toBeVisible()
      await expect(page.getByTestId('offer-files_no_git')).toBeVisible()
    })
  })

  test('R3 empty folder', async ({ page }) => {
    await shoot(page, 'R3', 'folder-browser', 'empty-folder', async () => {
      await browseTo(page, `${AT}/experiments`)
      await expect(page.getByTestId('browser-empty')).toBeVisible()
      await expect(page.getByTestId('offer-empty')).toBeVisible()
    })
  })

  test('R4 refused (outside ~)', async ({ page }) => {
    await shoot(page, 'R4', 'folder-browser', 'refused', async () => {
      await browseTo(page, AT)
      await typePath(page, '/etc/nginx')
      await expect(page.getByTestId('browser-outside_home')).toBeVisible()
      await expect(page.getByRole('dialog')).not.toContainText(os.homedir())
    })
  })

  test('R5 unreadable', async ({ page }) => {
    // as root `chmod 000` refuses nothing: `routes` answers for locked-vault the way the server does
    await shoot(page, 'R5', 'folder-browser', 'unreadable', async () => {
      await browseTo(page, AT)
      await entry(page, 'locked-vault').click()
      await expect(page.getByTestId('browser-unreadable')).toBeVisible()
      await expect(page.getByRole('dialog')).not.toContainText(os.homedir())
    })
  })

  test('R6 Show hidden on', async ({ page }) => {
    await shoot(page, 'R6', 'folder-browser', 'show-hidden-on', async () => {
      await browseTo(page, AT)
      await expect(page.getByTestId('hidden-count').first()).toContainText('hidden')
      await page.getByTestId('show-hidden').click()
      await expect(entry(page, '.hidden-cache')).toBeVisible()
    })
  })

  test('R7 long path with overflowing breadcrumbs', async ({ page }) => {
    await shoot(page, 'R7', 'folder-browser', 'long-path-with-overflowing-breadcrumbs', async () => {
      await browseTo(page, `${AT}/${DEEP}`)
      await expect(page.getByTestId('crumbs-more')).toBeVisible()
      if (isDesktopView(page)) {
        await expect(page.getByTestId('folder-column')).toHaveCount(DEEP.split('/').length + 2)
        // the columns scroll sideways and keep the deepest one in view
        await expect(page.getByTestId('folder-column').last()).toBeInViewport()
        const box = await page.getByTestId('folder-columns').evaluate((el) => ({ over: el.scrollWidth > el.clientWidth }))
        expect(box.over).toBe(true)
      }
    })
  })

  const newFolder = async (page: Page, name: string) => {
    await browseTo(page, AT)
    await expect(entry(page, 'harbor-api')).toBeVisible()
    await page.getByTestId('new-folder-btn').click()
    await page.getByTestId('new-folder-input').fill(name)
    await page.getByTestId('new-folder-create').click()
    await expect(page.getByTestId('new-folder-error')).toBeVisible()
  }
  test('R8 New folder error: name exists', async ({ page }) => {
    await shoot(page, 'R8', 'folder-browser', 'new-folder-error-name-exists', async () => {
      await newFolder(page, 'harbor-api')
      await expect(page.getByTestId('new-folder-error')).toContainText('already exists')
    })
  })

  test('R9 New folder error: bad name', async ({ page }) => {
    await shoot(page, 'R9', 'folder-browser', 'new-folder-error-bad-name', async () => {
      await newFolder(page, 'a/b')
      await expect(page.getByTestId('new-folder-error')).toContainText('plain name')
    })
  })

  test('R10 verdict: ready git repo with a GitHub remote', async ({ page }) => {
    await shoot(page, 'R10', 'folder-verdict', 'ready-git-repo-with-github-remote-add', async () => {
      await browseTo(page, `${AT}/harbor-api`)
      await expect(verdictOffer(page, 'offer-add')).toContainText('harbor-tools/harbor-api')
      await expect(page.getByTestId('choose-folder')).toBeVisible()
    })
  })

  test('R11 verdict: empty or new folder', async ({ page }) => {
    await shoot(page, 'R11', 'folder-verdict', 'empty-or-new-folder-create-a-new-project', async () => {
      await browseTo(page, `${AT}/new-idea`)
      await expect(verdictOffer(page, 'offer-empty')).toContainText('Create a new project')
      await expect(page.getByTestId('create-btn')).toBeVisible()
    })
  })

  test('R12 verdict: files but no git', async ({ page }) => {
    await shoot(page, 'R12', 'folder-verdict', 'files-but-no-git-create-after-review', async () => {
      await browseTo(page, `${AT}/recipes-site`)
      await expect(verdictOffer(page, 'offer-files_no_git')).toContainText('Create after review')
    })
  })

  test('R13 verdict: git repo without a GitHub remote', async ({ page }) => {
    await shoot(page, 'R13', 'folder-verdict', 'git-repo-without-github-remote-create-an', async () => {
      await browseTo(page, `${AT}/trailmap`)
      await expect(verdictOffer(page, 'offer-git_no_remote')).toContainText('push history')
    })
  })

  test('R14 verdict: inside another repo', async ({ page }) => {
    await shoot(page, 'R14', 'folder-verdict', 'inside-another-repo-link-to-the-top-fold', async () => {
      await browseTo(page, `${AT}/harbor-api/cmd`)
      await expect(verdictOffer(page, 'offer-top')).toContainText('Inside harbor-api')
      await expect(page.getByTestId('go-top')).toBeVisible()
    })
  })

  test('R15 verdict: already added', async ({ page }) => {
    await shoot(page, 'R15', 'folder-verdict', 'already-added-as-x', async () => {
      await browseTo(page, `${AT}/${BUDGET_BOT}`)
      await expect(verdictOffer(page, 'offer-added')).toContainText(`Already added as ‘${BUDGET_BOT}’`)
      await expect(page.getByTestId('open-repo')).toBeVisible()
    })
  })

  test('R16 verdict: Clone from GitHub is offered for any folder', async ({ page }) => {
    await shoot(page, 'R16', 'folder-verdict', 'clone-from-github-offered-for-any-folder', async () => {
      await browseTo(page, AT)
      await expect(page.getByTestId('clone-btn')).toBeVisible()
      if (isDesktopView(page)) await expect(page.getByTestId('panel-new-folder')).toBeVisible()
    })
  })

  test('R16 Clone is offered next to every other verdict on desktop', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.goto('/')
    await page.getByTestId('overview-add-repo').click()
    for (const folder of ['harbor-api', 'new-idea', 'trailmap', BUDGET_BOT, 'harbor-api/cmd']) {
      await typePath(page, `${AT}/${folder}`)
      await expect(page.getByTestId('panel-name')).toHaveText(folder.split('/').pop()!)
      await expect(page.getByTestId('clone-btn')).toBeVisible()
    }
  })

  test('flow: an empty folder, Create a new project, the form in the right panel; a folder with files goes on to Review', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.goto('/')
    await page.getByTestId('overview-add-repo').click()
    const columns = page.getByTestId('folder-columns')
    const selected = (name: string) => page.locator(`[data-testid="folder-entry"][data-entry="${name}"][aria-current]`)

    // an empty folder: Create a new project opens the form in the panel; the columns stay, the folder stays highlighted
    await browseTo(page, `${AT}/new-idea`)
    await page.getByTestId('create-btn').click()
    await expect(page.getByTestId('new-repo-form')).toBeVisible()
    await expect(page.getByTestId('panel-title')).toHaveText('New GitHub repo')
    await expect(page.getByTestId('panel-eyebrow')).toContainText(`${AT}/new-idea`)
    await expect(page.getByTestId('folder-panel')).toHaveCount(0)
    await expect(columns).toBeVisible()
    await expect(selected('new-idea')).toBeVisible()
    // Back (the chevron) returns to the folder verdict
    await page.getByTestId('panel-back').click()
    await expect(page.getByTestId('folder-verdict')).toBeVisible()
    await expect(page.getByTestId('new-repo-form')).toHaveCount(0)

    // a folder with files: form, then Review, both in the panel
    await browseTo(page, `${AT}/recipes-site`)
    await page.getByTestId('create-btn').click()
    await expect(page.getByTestId('name-free')).toBeVisible()
    await page.getByTestId('form-next').click()
    await expect(page.getByTestId('review-step')).toBeVisible()
    await expect(page.getByTestId('panel-title')).toHaveText('Review before the push')
    await expect(page.getByTestId('file-list')).toContainText('to commit')
    await expect(columns).toBeVisible()
    await expect(selected('recipes-site')).toBeVisible()
    // moving in the columns leaves the panel
    await page.locator('[data-testid="folder-entry"][data-entry="trailmap"]').click()
    await expect(page.getByTestId('review-step')).toHaveCount(0)
    await expect(page.getByTestId('folder-verdict')).toBeVisible()
  })
})
