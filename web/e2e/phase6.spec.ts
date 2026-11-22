// Phase 6 end to end (docs/repo-knowledge.md) on repo `zeta`, a pyproject repo shaped like eifo#174: its generic
// test check dies with `ImportError while loading conftest … No module named 'zeta_core'` (pytest exit 4), on main too.
// The steps share one repo and build on each other, so they run in order:
//   1 Knowledge inbox: approve to memory (file in the e2e Claude dir), reject, edit, destination flip + public warning,
//     approve to CLAUDE.md, Open PR (fake GitHub); the nav badge follows the pending count
//   2 Repo Settings: the env allow-list (names from .env; values never leave the server)
//   3 issue 1: Environment problem → Retry check re-runs the check → Close
//   4 issue 2 [fake:repair:true] [fake:learn]: repaired (diff), check passes, reviews, PR; the retro proposes a learning
//   5 Re-verify: the profile card; 6 issue 3: the setup row and profile checks; 7 editor: the check-kind select
import fs from 'node:fs'
import path from 'node:path'
import { expect, test, type APIRequestContext, type Page } from '@playwright/test'
import { E2E_CLAUDE_DIR, ZETA } from './global-setup'
import { api, card, createWorkflow, deleteWorkflow, openEditor, readFakeGithub, rp, wp } from './helpers'

const R = ZETA.id

interface Summary { ticket: string; seq: number; status: string }
interface StepRec {
  id: string; node_name: string; node_type: string; status: string; failure_category: string | null
  check_source: string | null; check_path: string | null; review: { kind: string; target: string | null } | null
  repair: { applied: boolean; check_path: string | null } | null
}
interface Rec { steps: StepRec[]; pr: { number: number } | null; retro: { status: string; items: string[] } | null; setup: { status: string; command: string } | null }

async function ready(request: APIRequestContext, n: number) {
  const res = await request.post(`${api(R)}/issues/${n}/move`, { data: { to: 'ready', workflow: 'default' } })
  expect(res.status(), await res.text()).toBeLessThan(300)
}
async function latestRun(request: APIRequestContext, ticket: number | string): Promise<Summary | undefined> {
  const runs = (await (await request.get(`${api(R)}/runs?ticket=${ticket}`)).json()) as Summary[]
  return runs.sort((a, b) => b.seq - a.seq)[0]
}
async function waitForStatus(request: APIRequestContext, ticket: number | string, status: string | RegExp, timeout = 120_000) {
  await expect.poll(async () => (await latestRun(request, ticket))?.status ?? 'none', { timeout }).toMatch(status)
}
async function record(request: APIRequestContext, ticket: number | string, seq = 1): Promise<Rec> {
  return ((await (await request.get(`${api(R)}/runs/${ticket}/${seq}`)).json()) as { record: Rec }).record
}
const named = (rec: Rec, name: string) => rec.steps.filter((s) => s.node_name === name)
const item = (page: Page, title: string | RegExp) => page.locator('[data-testid^="item-k"]').filter({ has: page.getByRole('heading', { name: title }) })
const memoryDir = () => path.join(E2E_CLAUDE_DIR, 'projects', fs.realpathSync(ZETA.dir).replace(/[^A-Za-z0-9]/g, '-'), 'memory')

test.describe.configure({ mode: 'serial' })

test.describe('phase 6', () => {
  test.skip(({ isMobile }) => isMobile, 'desktop')

  test('Knowledge: no profile yet; approve, reject, edit, destination flip, Open PR; the nav badge follows', async ({ page, request }) => {
    await page.goto(rp('/knowledge', R))
    await expect(page.getByRole('heading', { name: 'Knowledge', level: 1 })).toBeVisible()
    const profile = page.getByTestId('profile-card')
    await expect(profile.getByTestId('profile-empty')).toContainText('hasn’t verified how to run this repo')
    await expect(profile.getByTestId('profile-reverify')).toHaveText(/Verify/)
    const badge = page.getByTestId('nav-knowledge').getByTestId('nav-badge')
    await expect(badge).toHaveText('4')
    await expect(page.getByTestId('tab-count-pending')).toHaveText('4')

    // memory: approve writes a note into the (tmp) Claude dir, nothing else
    const deploy = item(page, 'Deploys go through the staging host')
    await expect(deploy.getByTestId('item-dest-memory')).toHaveAttribute('aria-checked', 'true')
    await expect(deploy.getByTestId('public-warning')).toHaveCount(0)
    await expect(deploy.getByTestId('item-type')).toContainText('Reference')
    await deploy.getByTestId('item-approve').click()
    await expect(page.getByText('Saved to memory')).toBeVisible()
    await expect(deploy).toHaveCount(0)
    await expect(badge).toHaveText('3')
    await expect.poll(() => fs.existsSync(path.join(memoryDir(), 'mifal-deploys-go-through-the-staging-host.md'))).toBe(true)
    const note = fs.readFileSync(path.join(memoryDir(), 'mifal-deploys-go-through-the-staging-host.md'), 'utf8')
    expect(note).toContain('source: mifal')
    expect(note).toContain('type: reference')
    expect(fs.readFileSync(path.join(memoryDir(), 'MEMORY.md'), 'utf8')).toContain('(mifal-deploys-go-through-the-staging-host.md)')

    // keyboard: select a card, `x` rejects it
    const prod = item(page, 'Ask before touching production data')
    await prod.getByRole('heading').click()
    await expect(prod).toHaveAttribute('data-selected', 'true')
    await page.keyboard.press('x')
    await expect(prod).toHaveCount(0)
    await expect(badge).toHaveText('2')

    // CLAUDE.md on a public repo: the warning; flipping to Memory hides it and says what the agent suggested
    const uv = item(page, 'Run the tests with uv')
    await expect(uv.getByTestId('item-dest-claude_md')).toHaveAttribute('aria-checked', 'true')
    await expect(uv.getByTestId('public-warning')).toContainText('This repo is public')
    await expect(uv.getByTestId('item-section')).toContainText('Testing')
    await uv.getByTestId('item-dest-memory').click()
    await expect(uv.getByTestId('public-warning')).toHaveCount(0)
    await expect(uv.getByTestId('item-flipped')).toHaveText('Agent suggested CLAUDE.md')
    await expect(uv.getByTestId('item-type')).toBeVisible()
    await uv.getByTestId('item-dest-claude_md').click()
    await expect(uv.getByTestId('public-warning')).toBeVisible()
    await expect(uv.getByTestId('item-flipped')).toHaveCount(0)

    // edit (keyboard `e` opens the form on the selected card; Esc cancels, ⌘/Ctrl+Enter saves)
    const lint = item(page, 'Lint before pushing')
    await lint.getByRole('heading').click()
    await expect(lint).toHaveAttribute('data-selected', 'true')
    await page.keyboard.press('e')
    await expect(lint.getByTestId('edit-title')).toBeFocused()
    await page.keyboard.press('Escape')
    await expect(lint.getByTestId('item-edit')).toHaveCount(0)
    await lint.getByTestId('item-edit-btn').click()
    await lint.getByTestId('edit-title').fill('Lint with ruff before pushing')
    await lint.getByTestId('edit-body').fill('`uv run ruff check .` must be clean before every push.')
    await lint.getByTestId('edit-save').click()
    const linted = item(page, 'Lint with ruff before pushing')
    await expect(linted.getByTestId('item-body')).toContainText('before every push')
    await page.reload()
    await expect(item(page, 'Lint with ruff before pushing')).toBeVisible()

    // approve both CLAUDE.md notes (button and `a`): they wait in "For CLAUDE.md" for one PR
    await item(page, 'Lint with ruff before pushing').getByTestId('item-approve').click()
    await expect(page.getByTestId('tab-count-pending')).toHaveText('1')
    await item(page, 'Run the tests with uv').getByRole('heading').click()
    await expect(item(page, 'Run the tests with uv')).toHaveAttribute('data-selected', 'true')
    await page.keyboard.press('a')
    await expect(page.getByTestId('empty-pending')).toBeVisible()
    await expect(badge).toHaveCount(0)
    await page.getByTestId('tab-claude_md').click()
    await expect(page.getByTestId('tab-count-claude_md')).toHaveText('2')
    await expect(page.getByTestId('pr-bar')).toContainText('2 approved notes ready')
    await expect(page.getByTestId('pr-bar')).toContainText('creates one')
    await page.getByTestId('open-pr').click()
    await expect(page.getByText('Pull request opened')).toBeVisible()
    await expect(page.getByTestId('empty-claude_md')).toBeVisible()
    await expect(page.getByTestId('open-pr-link')).toContainText(/PR #\d+ is open/)
    const prs = (readFakeGithub(ZETA) as unknown as { prs: { head: string; title: string }[] }).prs
    expect(prs.some((p) => p.head.startsWith('mifal/knowledge-') && p.title.includes('CLAUDE.md'))).toBe(true)
    await page.getByTestId('tab-history').click()
    const history = page.getByRole('list', { name: 'History' })
    await expect(history.locator('[data-status="applied"]')).toHaveCount(3)
    await expect(history.locator('[data-status="rejected"]')).toHaveCount(1)
    await expect(item(page, 'Run the tests with uv')).toContainText(/PR #\d+/)
  })

  test('Repo Settings: the env allow-list shows .env names and saves names only', async ({ page, request }) => {
    await page.goto(rp('/settings#env', R))
    const section = page.locator('#env')
    await expect(section.getByRole('heading', { name: 'Environment for agents and checks' })).toBeVisible()
    await expect(section.getByTestId('env-warning')).toContainText('Values are passed to agents')
    const token = section.getByTestId('env-row-ZETA_API_TOKEN')
    await expect(token).toContainText('In .env')
    await expect(section.getByTestId('env-row-LOCAL_ONLY')).toBeVisible()
    const toggle = section.getByTestId('env-toggle-ZETA_API_TOKEN')
    await expect(toggle).toHaveAttribute('aria-checked', 'false')
    await toggle.click()
    await expect(toggle).toHaveAttribute('aria-checked', 'true')
    await expect(section).toContainText('1 of 50')
    await page.getByTestId('settings-save').click()
    await expect(page.getByText('Settings saved')).toBeVisible()
    const env = await (await request.get(`${api(R)}/env`)).text()
    expect(env).not.toContain('e2e-fake-token')
    expect((JSON.parse(env) as { name: string; allowed: boolean }[]).find((c) => c.name === 'ZETA_API_TOKEN')?.allowed).toBe(true)
    const config = fs.readFileSync(path.join(ZETA.dir, '.mifal', 'config.yaml'), 'utf8')
    expect(config).toContain('ZETA_API_TOKEN')
    expect(config).not.toContain('e2e-fake-token')
  })

  test('issue 1: Environment problem in Review → Retry check re-runs the check → Close', async ({ page, request }) => {
    await ready(request, 1)
    await page.goto(wp('default', R))
    const c = page.getByTestId('list-review').getByTestId('card-1')
    await expect(c).toBeVisible({ timeout: 120_000 })
    await expect(c.getByTestId('review-1')).toContainText('Environment problem')
    const retry = c.getByTestId('answer-1')
    await expect(retry).toHaveText(/Retry check/)
    let rec = await record(request, 1)
    const tests = named(rec, 'Run tests')
    expect(tests[0].failure_category).toBe('environment')
    expect(named(rec, 'Coder')).toHaveLength(1) // the coder was not looped
    expect(named(rec, 'Repair Run tests')).toHaveLength(1)

    await retry.click()
    const panel = page.getByTestId('review-panel')
    await expect(panel.getByTestId('review-title')).toContainText('Environment problem')
    await expect(panel.getByTestId('review-diagnosis')).not.toBeEmpty()
    const send = panel.getByTestId('review-send')
    await expect(send).toHaveText(/Retry check/)
    await expect(send).toBeEnabled() // nothing typed: an empty answer means "retry"
    await send.click()
    await expect(panel).toHaveCount(0)
    // the check ran again, failed the same way: a second review, never a second repair
    await expect.poll(async () => named(await record(request, 1), 'Environment problem').length, { timeout: 90_000 }).toBe(2)
    await waitForStatus(request, 1, 'waiting')
    rec = await record(request, 1)
    expect(named(rec, 'Run tests')).toHaveLength(2)
    expect(named(rec, 'Repair Run tests')).toHaveLength(1)

    // the run view: the Environment badge, the source chip, the repair step (no fix)
    await page.goto(rp('/runs/1/1', R))
    const testRow = page.locator(`[data-step="${tests[0].id}"]`)
    await expect(testRow.getByTestId('failure-category')).toHaveText('Environment')
    await expect(testRow.getByTestId('check-source')).toHaveText('Test · generic')
    const repairRow = page.locator(`[data-step="${named(rec, 'Repair Run tests')[0].id}"]`)
    await repairRow.getByRole('button').first().click()
    await expect(repairRow.getByTestId('repair-fix')).toHaveText('No fix')
    await expect(repairRow.getByTestId('repair-applied')).toContainText('Nothing was changed')

    // Close: nothing to do
    await page.goto(wp('default', R))
    await page.getByTestId('list-review').getByTestId('answer-1').click()
    await panel.getByTestId('review-close').click()
    await panel.getByTestId('confirm-close').click()
    await waitForStatus(request, 1, 'succeeded')
    await expect(card(page, 1)).toHaveCount(0, { timeout: 30_000 })
  })

  test('issue 2 (eifo#174): environment, not code → Repair rewrites the check (diff) → passes → reviews → PR; the retro proposes a learning', async ({ page, request }) => {
    await ready(request, 2)
    await waitForStatus(request, 2, 'succeeded')
    const rec = await record(request, 2)
    const tests = named(rec, 'Run tests')
    expect(tests[0].failure_category).toBe('environment')
    expect(tests[1].status).toBe('succeeded')
    expect(tests[1].check_source).toBe('profile')
    expect(named(rec, 'Coder')).toHaveLength(1)
    const repair = named(rec, 'Repair Run tests')[0]
    expect(repair.repair?.applied).toBe(true)
    expect(rec.pr).not.toBeNull()

    await page.goto(rp('/runs/2/1', R))
    await expect(page.locator(`[data-step="${tests[0].id}"]`).getByTestId('failure-category')).toHaveText('Environment')
    await expect(page.locator(`[data-step="${tests[1].id}"]`).getByTestId('check-source')).toHaveText('Test · profile')
    const typecheck = page.locator(`[data-step="${named(rec, 'Typecheck')[0].id}"]`)
    await expect(typecheck).toContainText('No typecheck command for this repo')
    const repairRow = page.locator(`[data-step="${repair.id}"]`)
    await repairRow.getByRole('button').first().click()
    await expect(repairRow.getByTestId('repair-applied')).toContainText('Fix applied')
    const diff = repairRow.getByTestId('repair-diff')
    await expect(diff).toContainText(repair.repair!.check_path!)
    await expect(diff).toContainText('default_cmd=true')

    // the retro: "1 learning proposed" in the header, linking to the inbox, where the item links back to the run
    await expect(page.getByTestId('run-learnings')).toHaveText('1 learning proposed', { timeout: 60_000 })
    await expect(page.getByTestId('nav-knowledge').getByTestId('nav-badge')).toHaveText('1')
    await page.getByTestId('run-learnings').click()
    await expect(page).toHaveURL(/\/r\/zeta\/knowledge$/)
    const learned = item(page, /Learning from Add the CSV export/)
    await expect(learned).toBeVisible()
    await expect(learned.getByTestId('item-source')).toHaveText('From #2 · run 1')
    await learned.getByTestId('item-reject').click()
    await expect(learned).toHaveCount(0)
  })

  test('Re-verify: the profile card checks, then lists install and the commands', async ({ page, request }) => {
    await page.goto(rp('/knowledge', R))
    const profile = page.getByTestId('profile-card')
    // the repair above created an unverified profile with the rewritten test script
    await expect(profile.getByTestId('profile-status')).toHaveText('Not verified')
    await expect(profile.getByTestId('cmd-test')).toContainText('true')
    await profile.getByTestId('profile-reverify').click()
    await expect(page.getByText('Re-verifying how this repo runs')).toBeVisible()
    await waitForStatus(request, 'explore', 'succeeded')
    await expect(profile.getByTestId('profile-status')).toHaveAttribute('data-kind', /partial|failed|verified/, { timeout: 30_000 })
    await expect(profile.getByTestId('cmd-install')).toHaveAttribute('data-status', 'pass')
    await expect(profile.getByTestId('cmd-install')).toContainText('echo fake-install')
    await expect(profile.getByTestId('cmd-test')).toContainText('pytest -q')
    await expect(profile.getByTestId('cmd-typecheck')).toContainText('Not detected')
    await expect(profile.getByTestId('env-ZETA_API_TOKEN')).toContainText('Allowed')
    await expect(profile.getByTestId('env-ZETA_DB_URL')).toContainText('Not allowed')
    await expect(profile).toContainText(/On main [0-9a-f]{7}/)
    const view = (await (await request.get(`${api(R)}/profile`)).json()) as { stale: boolean; verifying: boolean; profile: { explore_run: unknown } }
    expect(view.stale).toBe(false)
    expect(view.verifying).toBe(false)
  })

  test('issue 3: the run installs first (setup row) and runs the profile checks', async ({ page, request }) => {
    await ready(request, 3)
    await waitForStatus(request, 3, 'succeeded', 150_000)
    const rec = await record(request, 3)
    expect(rec.setup?.status).toBe('pass')
    expect(rec.setup?.command).toBe('echo fake-install')
    await page.goto(rp('/runs/3/1', R))
    const setup = page.getByTestId('setup-row')
    await expect(setup).toHaveAttribute('data-status', 'pass')
    await expect(setup.getByTestId('setup-command')).toHaveText('echo fake-install')
    await setup.getByTestId('setup-toggle').click()
    await expect(setup).toContainText('fake-install')
    const first = named(rec, 'Run tests')[0]
    await expect(page.locator(`[data-step="${first.id}"]`).getByTestId('check-source')).toHaveText('Test · profile')
    // no automatic re-verify: the profile's fingerprint is current
    const explores = (await (await request.get(`${api(R)}/runs?ticket=explore`)).json()) as Summary[]
    expect(explores).toHaveLength(1)
  })

  test('editor: a check node picks the repo’s check by kind (Test · Lint · Typecheck · Build, above specific scripts)', async ({ page, request }) => {
    const id = await createWorkflow(request, 'template', 'p6kind', R)
    try {
      await openEditor(page, id, R)
      await page.getByTestId('node-n_tests').click()
      const select = page.getByTestId('inspector-check-select')
      await expect(select).toContainText('Test')
      await expect(page.getByTestId('check-kind-note')).toContainText('from its profile')
      await select.click()
      await expect(page.getByRole('group', { name: "Repo's check (follows the profile)" })).toBeVisible()
      await expect(page.getByRole('group', { name: 'Specific script' })).toBeVisible()
      await page.getByTestId('inspector-check-select-option-kind:lint').click()
      await expect(select).toContainText('Lint')
      // the autosaved draft binds the node to the kind, not a script
      await expect.poll(async () => {
        const d = (await (await request.get(`${api(R)}/workflows/${id}`)).json()) as { draft: { nodes: { id: string; check_kind?: string | null; check_id?: number | null }[] } | null }
        const n = d.draft?.nodes.find((x) => x.id === 'n_tests')
        return n ? `${n.check_kind}/${n.check_id}` : 'none'
      }, { timeout: 15_000 }).toBe('lint/null')
    } finally {
      await deleteWorkflow(request, id, R)
    }
  })
})
