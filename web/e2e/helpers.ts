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

/** Nodes of the Development template (`dev/standard.yaml`): Start, Planner, Research, Planner questions, Coder, Verify
 * task, Run tests, Lint, Typecheck (phase 6), five reviewers, All reviews, End. */
export const DEV_TEMPLATE_NODES = 16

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
