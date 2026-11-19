import fs from 'node:fs'
import { expect, type APIRequestContext, type Page } from '@playwright/test'
import { ALPHA, type E2ERepo } from './global-setup'

/** Repo-scoped API prefix (alpha unless given). */
export const api = (repo = 'alpha') => `/api/repos/${repo}`
/** Repo-scoped page path. */
export const rp = (sub = '', repo = 'alpha') => `/r/${repo}${sub}`

let counter = 0
export function uniqueName(prefix = 'e2e') {
  counter += 1
  return `${prefix}-${Date.now().toString(36)}-${counter}-${Math.random().toString(36).slice(2, 6)}`
}

/** Create a factory through the API. `template` copies the seeded default. */
export async function createFactory(
  request: APIRequestContext,
  source: 'empty' | 'template' = 'template',
  prefix = 'e2e',
  repo = 'alpha',
) {
  const name = uniqueName(prefix)
  const res = await request.post(`${api(repo)}/factories`, { data: { name, source } })
  expect(res.status(), await res.text()).toBe(201)
  return name
}

export async function deleteFactory(request: APIRequestContext, name: string, repo = 'alpha') {
  await request.delete(`${api(repo)}/factories/${name}`)
}

export async function openEditor(page: Page, name: string, repo = 'alpha') {
  await page.goto(rp(`/f/${name}`, repo))
  await expect(page.getByTestId('editor-canvas')).toBeVisible()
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

/** Make `name` the active factory through the API (call in a `beforeAll`; idempotent). */
export async function setActiveFactory(request: APIRequestContext, name = 'default', repo = 'alpha') {
  // several workers call this at once: skip when already active, retry transient failures
  for (let attempt = 0; attempt < 4; attempt++) {
    const cur = await request.get(`${api(repo)}/runtime`)
    if (cur.ok() && ((await cur.json()) as { active_factory: string | null }).active_factory === name) return
    const res = await request.put(`${api(repo)}/runtime/active-factory`, { data: { name } })
    if (res.status() === 200) return
    if (attempt === 3) expect(res.status(), await res.text()).toBe(200)
    await new Promise((r) => setTimeout(r, 300))
  }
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

/** Add an issue to the fake GitHub (picked up on the next 1 s sync). Returns its number. */
export function addFakeIssue(number: number, title: string, labels: string[] = [], repo: E2ERepo = ALPHA): number {
  const s = readFakeGithub(repo)
  const now = new Date().toISOString()
  s.issues.push({
    number, title, body: `${title}\n\nAdded by an e2e test.`, state: 'open', url: `https://github.com/${repo.slug}/issues/${number}`,
    author: 'octocat', labels, assignees: [], comments_count: 0, created_at: now, updated_at: now, comments: [],
  })
  fs.writeFileSync(repo.fakeGithub, JSON.stringify(s, null, 2))
  return number
}

/** A board card by issue number. */
export function card(page: Page, n: number) {
  return page.getByTestId(`card-${n}`)
}

/** Slow, stepped mouse drag (dnd-kit's MouseSensor needs real movement past its activation distance). */
export async function dragTo(page: Page, from: ReturnType<Page['locator']>, to: ReturnType<Page['locator']>, opts: { toYOffset?: number } = {}) {
  await from.scrollIntoViewIfNeeded()
  const a = (await from.boundingBox())!
  const b = (await to.boundingBox())!
  await page.mouse.move(a.x + a.width / 2, a.y + 20)
  await page.mouse.down()
  await page.mouse.move(a.x + a.width / 2 + 12, a.y + 30, { steps: 4 })
  await page.mouse.move(b.x + b.width / 2, b.y + (opts.toYOffset ?? Math.min(b.height / 2, 40)), { steps: 20 })
  await page.waitForTimeout(150)
  await page.mouse.up()
}
