import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { expect, test } from '@playwright/test'
import { BETA_TITLES, E2E_TOGGLES_PORT, makeRepo, seedFakeGithub, THETA } from './global-setup'
import { VIEWER } from './e2e-config'
import { api, wp } from './helpers'

// Prod verify end to end (fake agent, fake GitHub, fake deploy.sh, the fake toggle service as "prod"):
// a task runs, its PR is merged by the merge manager, and the card walks Merge → Done only after the deploy and the
// smoke tests. The spec owns the repo `theta` (registered here, like gamma in add-repo.spec.ts) and issue #1 in it.
test.describe.configure({ mode: 'serial' })

const PROD = `http://127.0.0.1:${E2E_TOGGLES_PORT}`
const DEPLOY = `#!/usr/bin/env bash
DIR="$(cd "$(dirname "$0")" && pwd)"
case "$1" in
  deploy) echo "$@" >> "$DIR/calls.log"; echo "{\\"status\\":\\"ok\\",\\"release\\":\\"r\${2:0:7}\\",\\"url\\":\\"${PROD}\\",\\"summary\\":\\"deployed\\"}" ;;
  current) echo "{\\"status\\":\\"ok\\",\\"release\\":\\"r0\\",\\"url\\":\\"${PROD}\\",\\"summary\\":\\"live\\"}" ;;
esac
`

test.describe('prod verify', () => {
  test.skip(({ isMobile }) => isMobile, 'desktop only')

  test.beforeAll(async ({ request }) => {
    fs.rmSync(THETA.dir, { recursive: true, force: true })
    fs.rmSync(THETA.origin, { recursive: true, force: true })
    makeRepo(THETA, '# prod-svc\n\nA service with a prod (Prod verify e2e).\n')
    seedFakeGithub(THETA, BETA_TITLES)
    const res = await request.post('/api/repos', { data: { path: THETA.dir, id: 'theta', name: 'theta', explore: false }, timeout: 120_000 })
    expect(res.status(), await res.text()).toBe(201)
    // the origin is a local bare repo with no GitHub slug: name it, like the other e2e repos
    fs.appendFileSync(path.join(THETA.dir, '.mifal', 'config.yaml'), `runtime:\n  repo: ${THETA.slug}\n`)
    const prod = path.join(THETA.dir, '.mifal', 'prod')
    fs.mkdirSync(prod, { recursive: true })
    fs.writeFileSync(path.join(prod, 'deploy.sh'), DEPLOY)
    fs.writeFileSync(path.join(prod, 'prod.yaml'), `url: ${PROD}\nsmoke_token_env: MIFAL_TOGGLES_E2E_ADMIN_TOKEN\ndeploy_timeout_s: 30\n`)
    fs.mkdirSync(path.join(THETA.dir, 'smoke'), { recursive: true })
    fs.writeFileSync(path.join(THETA.dir, 'smoke', 'api.yaml'), '- name: toggle list\n  path: /__mifal/toggles\n  auth: api_token\n  status: 200\n')
    execFileSync('chmod', ['+x', path.join(prod, 'deploy.sh')])
  })

  test.afterAll(async ({ request }) => {
    const settings = await (await request.get('/api/settings')).json()
    await request.put('/api/settings', { data: { ...settings, merge_manager: false, pause_deploys: false } })
    await request.delete('/api/repos/theta').catch(() => {})
  })

  test('a merged task is Done only after the deploy and the smoke tests', async ({ page, request }) => {
    test.setTimeout(240_000)
    const settings = await (await request.get('/api/settings')).json()
    expect((await request.put('/api/settings', { data: { ...settings, merge_manager: true, pause_deploys: false } })).ok()).toBe(true)
    const rules = { method: 'squash', levels: { low: 'auto', medium: 'auto', high: 'auto' }, auto_authors: ['octocat', VIEWER] }
    expect((await request.put(`${api('theta')}/workflows/default/merge-rules`, { data: rules })).ok()).toBe(true)

    // the node is in the dev template; the board's mode decides: Ask first, to see the approval
    await page.goto(wp('default', 'theta'))
    await expect(page.getByTestId('prod-verify-mode')).toContainText('Off')
    await page.getByTestId('prod-verify-mode').click()
    await page.getByRole('option', { name: 'Ask before deploy' }).click()
    await expect(page.getByTestId('column-deploying')).toBeVisible()
    await expect(page.getByTestId('column-verifying')).toBeVisible()
    await expect(page.getByTestId('column-verified')).toBeVisible()

    const move = await request.post(`${api('theta')}/issues/1/move`, { data: { to: 'ready', workflow: 'default' } })
    expect(move.ok(), await move.text()).toBe(true)
    // the fake agent finishes the task: its card waits in the Merge column with an open PR
    await expect(page.getByTestId('column-done').getByTestId('card-1')).toBeVisible({ timeout: 120_000 })
    // The fake GitHub invents a head commit for a PR; the merge manager only merges the commit the run verified.
    const board = (await (await request.get(`${api('theta')}/workflows/default/board`)).json()) as { cards: { number: number; run: { seq: number; pr: { number: number } } }[] }
    const run = board.cards.find((c) => c.number === 1)!.run
    const record = (await (await request.get(`${api('theta')}/runs/1/${run.seq}`)).json()) as { record: { verified_sha: string } }
    execFileSync(
      'uv',
      ['run', 'python', '-c', 'import sys; from pathlib import Path; from mifal.github.fake import FakeGitHub; FakeGitHub(Path(sys.argv[1])).set_head_sha(int(sys.argv[2]), sys.argv[3])', THETA.fakeGithub, String(run.pr.number), record.record.verified_sha],
      { cwd: path.resolve(process.cwd(), '../server'), stdio: 'inherit', env: { ...process.env, MIFAL_FAKE: '1' } },
    )
    const merge = await request.post(`${api('theta')}/workflows/default/merge`, { data: { number: 1 } })
    expect(merge.ok(), await merge.text()).toBe(true)

    // Ask mode: the verify run waits for the approval and nothing is deployed
    const approve = page.getByTestId('column-deploying').getByTestId('deploy-merged-button') // one button for everything merged
    await expect(page.getByTestId('column-deploying').getByTestId('card-1')).toBeVisible({ timeout: 90_000 })
    await expect(page.getByTestId('verify-waits-1')).toContainText('Goes live with the next deploy')
    await expect(approve).toBeVisible({ timeout: 30_000 })
    expect(fs.existsSync(path.join(THETA.dir, '.mifal', 'prod', 'calls.log'))).toBe(false)

    await approve.click()
    // a first deploy: nobody knows what is live, so the page asks for a typed "yes" and nothing is deployed before it
    await expect(page.getByTestId('deploy-merged-yes')).toBeVisible({ timeout: 30_000 })
    expect(fs.existsSync(path.join(THETA.dir, '.mifal', 'prod', 'calls.log'))).toBe(false)
    await page.getByTestId('deploy-merged-yes').fill('yes')
    await page.getByTestId('deploy-merged-confirm').click()
    const done = page.getByTestId('column-verified').getByTestId('card-1')
    await expect(done).toBeVisible({ timeout: 120_000 })
    await expect(page.getByTestId('verify-release-1')).toHaveText(/^r[0-9a-f]{7}$/)
    await expect(page.getByTestId('verify-url-1')).toHaveAttribute('href', PROD)
    const calls = fs.readFileSync(path.join(THETA.dir, '.mifal', 'prod', 'calls.log'), 'utf8').trim().split('\n')
    expect(calls).toHaveLength(1)
    expect(calls[0]).toMatch(/^deploy [0-9a-f]{40}$/)

    // the run page shows the verify run with its release
    await done.getByRole('link', { name: /^View run \d+$/ }).click()
    await expect(page.getByTestId('run-verify')).toBeVisible()
    await expect(page.getByTestId('run-verify-release')).toContainText('release r')
  })

  test('Pause all deploys shows a banner on the board', async ({ page, request }) => {
    const settings = await (await request.get('/api/settings')).json()
    await request.put('/api/settings', { data: { ...settings, pause_deploys: true } })
    await page.goto(wp('default', 'theta'))
    await expect(page.getByTestId('deploys-paused-banner')).toBeVisible()
    await request.put('/api/settings', { data: { ...settings, pause_deploys: false } })
    await expect(page.getByTestId('deploys-paused-banner')).toHaveCount(0, { timeout: 15_000 })
  })
})
