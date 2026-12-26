import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import { expect, type APIRequestContext, type Page } from '@playwright/test'
import { ALPHA, type E2ERepo } from './global-setup'
import { VIEWER } from './e2e-config'

/** Repo-scoped API prefix (alpha unless given). */
export const api = (repo = 'alpha') => `/api/repos/${repo}`
/** Repo-scoped page path. */
export const rp = (sub = '', repo = 'alpha') => `/r/${repo}${sub}`

let counter = 0
export function uniqueName(prefix = 'e2e') {
  counter += 1
  return `${prefix}-${Date.now().toString(36)}-${counter}-${Math.random().toString(36).slice(2, 6)}`
}

/** Create a workflow through the API (new workflows are inactive). Returns its id (the unique name slugs to itself). */
export async function createWorkflow(
  request: APIRequestContext,
  source: 'empty' | 'template' = 'template',
  prefix = 'e2e',
  repo = 'alpha',
  type = 'dev',
) {
  const id = uniqueName(prefix).toLowerCase()
  const res = await request.post(`${api(repo)}/workflows`, { data: { id, name: `zz ${id}`, description: `E2E workflow ${id}`, type, source } })
  expect(res.status(), await res.text()).toBe(201)
  return id
}

/** Delete a workflow (deactivating it first); never throws. */
export async function deleteWorkflow(request: APIRequestContext, id: string, repo = 'alpha') {
  await request.put(`${api(repo)}/workflows/${id}/active`, { data: { version: null } }).catch(() => {})
  await request.delete(`${api(repo)}/workflows/${id}`).catch(() => {})
}

export async function openEditor(page: Page, id: string, repo = 'alpha') {
  await page.goto(rp(`/workflows/${id}`, repo))
  await expect(page.getByTestId('editor-canvas')).toBeVisible()
}

/** Board path of a workflow. */
export const wp = (workflow = 'default', repo = 'alpha') => `/r/${repo}/w/${workflow}`

export async function workflowDetail(request: APIRequestContext, id: string, repo = 'alpha') {
  const res = await request.get(`${api(repo)}/workflows/${id}`)
  expect(res.status(), await res.text()).toBe(200)
  return (await res.json()) as {
    meta: { id: string; name: string; type: string; active_version: number | null; description: string }
    versions: { version: number; note: string | null }[]
    draft: { nodes: { id: string; name: string; type: string }[]; edges: unknown[] } | null
    latest: { nodes: { id: string; name: string; type: string }[]; edges: { source: string; target: string; outcome: string }[] } | null
    latest_version: number | null
    has_draft: boolean
  }
}

/** Set the active version (null = deactivate) through the API. */
export async function setActive(request: APIRequestContext, id: string, version: number | null, repo = 'alpha') {
  for (let attempt = 0; attempt < 4; attempt++) {
    const res = await request.put(`${api(repo)}/workflows/${id}/active`, { data: { version } })
    if (res.status() === 200) return
    if (attempt === 3) expect(res.status(), await res.text()).toBe(200)
    await new Promise((r) => setTimeout(r, 300))
  }
}

/**
 * Nodes of the Development template (`dev/standard.yaml`), read from the API so a change to the template never
 * breaks a spec that only asks "is every node drawn".
 */
export async function devTemplateNodes(request: APIRequestContext) {
  const res = await request.get('/api/workflow-templates?type=dev')
  expect(res.status(), await res.text()).toBe(200)
  const list = (await res.json()) as { id: string; graph: { nodes: unknown[] } }[]
  const tpl = list.find((t) => t.id === 'standard')
  expect(tpl, 'the dev template "standard" is listed').toBeTruthy()
  const n = tpl!.graph.nodes.length
  expect(n).toBeGreaterThan(2)
  return n
}

/** Set a ticket's own autonomy level. The issue must be in the server's cache first, so this polls until it is. */
export async function setAutonomy(request: APIRequestContext, n: number, level: number | null, repo = 'alpha') {
  await expect
    .poll(async () => (await request.put(`${api(repo)}/issues/${n}/autonomy`, { data: { level } })).status(), { timeout: 30_000 })
    .toBe(200)
}

/** Claim an unclaimed ticket for a workflow's Backlog (a ticket with no board shows only on Triage, #522). */
export async function claimToBacklog(request: APIRequestContext, n: number, workflow = 'default', repo = 'alpha') {
  const res = await request.post(`${api(repo)}/issues/${n}/move`, { data: { to: 'backlog', workflow } })
  expect(res.status(), await res.text()).toBeLessThan(300)
}

/**
 * Put a ticket on a workflow's board when it is not there yet (an unclaimed ticket shows only on Triage, #522), and wait
 * until the board lists it. A ticket that is already on the board (any column) is left alone. The ticket may not be
 * synced yet, so the claim is retried until the server knows it.
 */
export async function ensureInBacklog(request: APIRequestContext, n: number, repo = 'alpha', workflow = 'default') {
  const onBoard = async () => {
    const res = await request.get(`${api(repo)}/workflows/${workflow}/board`)
    if (res.status() !== 200) return false
    return ((await res.json()) as { cards: { number: number }[] }).cards.some((c) => c.number === n)
  }
  if (await onBoard()) return
  await expect
    .poll(async () => (await request.post(`${api(repo)}/issues/${n}/move`, { data: { to: 'backlog', workflow } })).status(), { timeout: 30_000 })
    .toBeLessThan(300)
  await expect.poll(onBoard, { timeout: 30_000 }).toBe(true)
}

/**
 * A ticket number of its own for each try of a test: Playwright retries a failed test, and a retry that meets the
 * first try's run or PR gets a 409 that hides the first error. The seeded number on the first try, +1000 per retry.
 */
export function ownIssue(base: number, testInfo: { retry: number }): number {
  return base + 1000 * testInfo.retry
}

/**
 * Wait until the desktop header has its final form. The page draws a header while it loads and mounts it again when the
 * repo list has arrived; a menu opened in between closes. The runtime pill only shows in the final one.
 */
export async function headerReady(page: Page) {
  await expect(page.getByTestId('runtime-pill')).toBeVisible()
}

/** A header destination: in the bar when it fits, else in the More menu (opened here). */
export async function navEntry(page: Page, id: string) {
  const inBar = page.getByTestId(`nav-${id}`)
  if (!(await inBar.isVisible())) await page.getByTestId('nav-more').click()
  const item = page.getByTestId(`nav-${id}`)
  await expect(item).toBeVisible()
  return item
}

export function nodes(page: Page) {
  return page.locator('[data-testid^="node-"]')
}

export async function nodeCount(page: Page) {
  return nodes(page).count()
}

/** Wait until the canvas shows exactly `n` nodes. */
export async function expectNodeCount(page: Page, n: number) {
  await expect(nodes(page)).toHaveCount(n)
}

export async function noHorizontalScroll(page: Page) {
  return page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)
}

export interface FakeIssue {
  number: number
  title: string
  body: string
  state: 'open' | 'closed'
  url: string
  author: string | null
  labels: string[]
  assignees: string[]
  comments_count: number
  created_at: string
  updated_at: string
  comments: unknown[]
}
interface FakeState { issues: FakeIssue[]; [k: string]: unknown }

/** Read the fake GitHub state the server persists (it is a plain JSON file). */
export function readFakeGithub(repo: E2ERepo = ALPHA): FakeState {
  return JSON.parse(fs.readFileSync(repo.fakeGithub, 'utf8')) as FakeState
}

/**
 * Change the fake GitHub's file while the server runs. The server reads, changes and writes the same file under
 * `flock` on `<file>.lock`; Node has no flock, so a few lines of Python take the same lock and swap the file in one
 * step. Without it one side erases what the other just wrote: an issue that never reaches the board, a lost label.
 */
const EDIT = `
import fcntl, json, os, sys
path, change = sys.argv[1], json.loads(sys.argv[2])
with open(path + ".lock", "a") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    with open(path, encoding="utf-8") as fh:
        state = json.load(fh)
    state["issues"] += change.pop("issues", [])
    state.update(change)
    tmp = f"{path}.e2e-{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2)
    os.replace(tmp, path)
`

/** `issues` are added; any other key replaces the one in the file. */
export function editFakeGithub(change: Partial<FakeState>, repo: E2ERepo = ALPHA): void {
  execFileSync('python3', ['-I', '-c', EDIT, repo.fakeGithub, JSON.stringify(change)], { stdio: ['ignore', 'ignore', 'inherit'] })
}

export interface NewFakeIssue { number: number; title: string; labels?: string[]; /** default: the account mifal runs as (the owner) */ author?: string }

/** Add issues to the fake GitHub in one write (picked up on the next 1 s sync). */
export function addFakeIssues(issues: NewFakeIssue[], repo: E2ERepo = ALPHA): void {
  const now = new Date().toISOString()
  editFakeGithub({
    issues: issues.map(({ number, title, labels = [], author = VIEWER }) => ({
      number, title, body: `${title}\n\nAdded by an e2e test.`, state: 'open', url: `https://github.com/${repo.slug}/issues/${number}`,
      author, labels, assignees: [], comments_count: 0, created_at: now, updated_at: now, comments: [],
    })),
  }, repo)
}

/** Add an issue to the fake GitHub (picked up on the next 1 s sync). Returns its number. */
export function addFakeIssue(number: number, title: string, labels: string[] = [], repo: E2ERepo = ALPHA): number {
  addFakeIssues([{ number, title, labels }], repo)
  return number
}

/** A board card by issue number. */
export function card(page: Page, n: number) {
  return page.getByTestId(`card-${n}`)
}

/** Slow, stepped mouse drag (dnd-kit's MouseSensor needs real movement past its activation distance). */
export async function dragTo(page: Page, from: ReturnType<Page['locator']>, to: ReturnType<Page['locator']>, opts: { toYOffset?: number } = {}) {
  // centre the card in its (scrolling) column: a card cut off at the column's bottom edge sits in dnd-kit's auto-scroll
  // zone, and the drag never starts (the board is shorter since phase 6's Verify banner)
  await from.evaluate((el) => el.scrollIntoView({ block: 'center', inline: 'nearest' }))
  const a = (await from.boundingBox())!
  const b = (await to.boundingBox())!
  await page.mouse.move(a.x + a.width / 2, a.y + 20)
  await page.mouse.down()
  await page.mouse.move(a.x + a.width / 2 + 12, a.y + 30, { steps: 4 })
  await page.mouse.move(b.x + b.width / 2, b.y + (opts.toYOffset ?? Math.min(b.height / 2, 40)), { steps: 20 })
  await page.waitForTimeout(150)
  await page.mouse.up()
}

/**
 * Open the More menu (desktop) or the More sheet (phone) and return the locator of one destination in it
 * (workflows, logs, settings = repo settings, toggles, skills, global-settings, followups on the phone).
 */
export async function moreItem(page: Page, id: string, isMobile: boolean) {
  await page.getByTestId(isMobile ? 'tab-more' : 'nav-more').click()
  const item = page.getByTestId(isMobile ? `sheet-${id}` : `nav-${id}`)
  await expect(item).toBeVisible()
  return item
}
