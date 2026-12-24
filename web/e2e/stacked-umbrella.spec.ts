import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { expect, test, type APIRequestContext } from '@playwright/test'
import { IOTA, makeRepo, seedFakeGithub } from './global-setup'
import { api, editFakeGithub, readFakeGithub, wp } from './helpers'

// Stacked umbrellas end to end (fake agent, fake GitHub): an umbrella with a three-ticket chain is started with
// "Start stack"; its card lists the sub-tickets as a tree with their state, the second ticket stacks on the first
// ("on #2"), the run page shows the stack, and once the pull requests are merged and the issues closed the umbrella
// closes with a summary. The spec owns the repo `iota` (registered here, like theta in prod-verify.spec.ts) and
// turns mifal's `mifal-167-umbrellas` toggle on for its duration, so it runs serially on the desktop project only.
test.describe.configure({ mode: 'serial' })

const TITLES: [string, string, string[]][] = [
  ['Umbrella: ship the stack', 'Three parts, one after the other.', []],
  ['Part one: schema', 'Add the schema.', []],
  ['Part two: api', 'Add the api on top of the schema.', []],
  ['Part three: ui', 'Add the ui on top of the api.', []],
]

async function setUmbrellas(request: APIRequestContext, on: boolean) {
  const res = await request.put('/api/features/mifal-167-umbrellas', { data: { state: on ? 'on' : 'off' } })
  expect(res.ok(), await res.text()).toBe(true)
}

/** Merge the pull requests and close the issues in the fake GitHub, bottom of the stack first. */
function mergeAndClose(prs: number[], issues: number[]) {
  const code = `
import sys
from pathlib import Path
from mifal.github.fake import FakeGitHub
gh = FakeGitHub(Path(sys.argv[1]))
for pr in sys.argv[2].split(','):
    gh.merge_pr(int(pr))
for n in sys.argv[3].split(','):
    gh.close_issue(int(n))
`
  execFileSync('uv', ['run', 'python', '-c', code, IOTA.fakeGithub, prs.join(','), issues.join(',')], {
    cwd: path.resolve(process.cwd(), '../server'), stdio: 'inherit', env: { ...process.env, MIFAL_FAKE: '1' },
  })
}

test.describe('stacked umbrella', () => {
  test.skip(({ isMobile }) => isMobile, 'desktop only')

  test.beforeAll(async ({ request }) => {
    fs.rmSync(IOTA.dir, { recursive: true, force: true })
    fs.rmSync(IOTA.origin, { recursive: true, force: true })
    makeRepo(IOTA, '# stacks\n\nA repo with a stacked umbrella (e2e).\n')
    seedFakeGithub(IOTA, TITLES)
    editFakeGithub({ sub_issues: { 1: [2, 3, 4] }, blocked_by: { 3: [2], 4: [3] } }, IOTA)
    const res = await request.post('/api/repos', { data: { path: IOTA.dir, id: 'iota', name: 'iota', explore: false }, timeout: 120_000 })
    expect(res.status(), await res.text()).toBe(201)
    fs.appendFileSync(path.join(IOTA.dir, '.mifal', 'config.yaml'), `runtime:\n  repo: ${IOTA.slug}\n`)
    // a board's Backlog lists only claimed tickets (#522); these tickets are unclaimed fake issues, so iota's board lists every open one
    const board = await request.patch(`${api('iota')}/workflows/default`, { data: { backlog: 'all' } })
    expect(board.status(), await board.text()).toBe(200)
    await setUmbrellas(request, true)
  })

  test.afterAll(async ({ request }) => {
    await setUmbrellas(request, false)
    await request.delete('/api/repos/iota').catch(() => {})
  })

  test('from Ready on the umbrella to the umbrella closing', async ({ page, request }) => {
    test.setTimeout(300_000)
    await page.goto(wp('default', 'iota'))

    // the umbrella card lists its sub-tickets in stack order, indented under the one they stack on
    const umbrella = page.getByTestId('card-1')
    await expect(umbrella).toBeVisible({ timeout: 30_000 })
    for (const n of [2, 3, 4]) await expect(umbrella.getByTestId(`sub-ticket-${n}`)).toBeVisible()
    await expect(umbrella.getByTestId('stack-progress')).toContainText('0/3 merged')
    await expect(umbrella.getByTestId('sub-ticket-3')).toContainText('Part two: api')
    await expect(umbrella.locator('li li li').getByTestId('sub-ticket-4')).toBeVisible() // #4 sits two levels down

    // the preview explains what "Start stack" does, then moves the umbrella to Ready
    await umbrella.getByRole('button').first().click()
    const sheet = page.getByTestId('issue-sheet')
    await expect(sheet.getByTestId('issue-sheet-stack-note')).toContainText('Each stacks on the one it depends on')
    await sheet.getByRole('button', { name: 'Start stack' }).click()
    await expect(umbrella.getByTestId('umbrella-1')).toContainText('Tracking', { timeout: 30_000 })

    // the first ticket runs and passes review; the second starts on top of it
    await expect(umbrella.getByTestId('sub-ticket-2')).toContainText(/Ready to merge/, { timeout: 150_000 })
    await expect(page.getByTestId('stack-on-3')).toContainText('on #2', { timeout: 150_000 })
    await expect(umbrella.getByTestId('sub-ticket-3')).not.toContainText('Waiting for blocker', { timeout: 60_000 })
    await expect(umbrella.getByTestId('sub-ticket-4')).toContainText(/Ready to merge/, { timeout: 150_000 })

    // the run page of the middle ticket shows the stack: #4 above, #2 below
    const board = (await (await request.get(`${api('iota')}/workflows/default/board`)).json()) as {
      cards: { number: number; run: { seq: number; ticket: string; pr: { number: number } | null } | null }[]
    }
    const byNumber = new Map(board.cards.map((c) => [c.number, c.run]))
    const prs = [2, 3, 4].map((n) => byNumber.get(n)?.pr?.number)
    expect(prs.every((p) => p != null)).toBe(true)
    await page.goto(`/r/iota/runs/3/${byNumber.get(3)!.seq}`)
    const strip = page.getByTestId('stack-strip')
    await expect(strip).toBeVisible()
    await expect(strip.getByTestId('stack-below-2')).toBeVisible()
    await expect(strip.getByTestId('stack-above-4')).toBeVisible()

    // the pull requests merge bottom-up and the issues close: the umbrella closes with a summary
    mergeAndClose(prs as number[], [2, 3, 4])
    await expect.poll(
      () => readFakeGithub(IOTA).issues.find((i) => i.number === 1)?.state,
      { timeout: 90_000, intervals: [1000] },
    ).toBe('closed')
    await page.goto(`${wp('default', 'iota')}?issue=1`)
    await expect(page.getByTestId('issue-sheet-summary')).toBeVisible({ timeout: 30_000 })
    await expect(page.getByTestId('issue-sheet-stack')).toContainText('3/3 merged')
  })
})
