import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { execFileSync } from 'node:child_process'

export const E2E_PORT = 8790
export const E2E_PROJECT = path.join(os.tmpdir(), 'mifal-e2e-project')
export const E2E_ORIGIN = `${E2E_PROJECT}-origin.git`
export const E2E_AGENT = `${E2E_PROJECT}-agent.yaml`
export const E2E_FAKE_GITHUB = path.join(E2E_PROJECT, '.mifal', 'runtime', 'fake-github.json')

/**
 * The server is shared by every spec and `fullyParallel` is on, so specs must not touch each other's issues.
 * Issue ownership (fake GitHub issues 1-12):
 *   board.spec.ts            1-6   (desktop project: 1-3, mobile project: 4-6)
 *   runs specs (W2)          7-9
 *   onboarding / settings    10-12
 * Issue 5's "Code review" step requests changes on attempt 1 (see the agent script below).
 */
const TITLES: [string, string, string[]][] = [
  ['Add dark mode toggle to the settings page', 'Users keep asking for a dark theme.\n\n- toggle in the header\n- remember the choice', ['enhancement', 'ui']],
  ['Crash when the config file is empty', 'Starting the app with an empty `config.yaml` throws a stack trace.', ['bug']],
  ['Paginate the issues table', 'The table loads every row at once and gets slow past 500 issues.', ['enhancement']],
  ['Rename the `foo` option to `bar`', 'The option name is confusing. Rename it across code and docs.', ['good first issue']],
  ['Support CSV export', 'Add an export button that downloads the current view as CSV.', ['enhancement', 'ui']],
  ['Retry failed webhook deliveries', 'Webhooks that return 5xx are dropped. Retry with backoff.', ['bug']],
  ['Fix typo in the README', 'Line 12 says "recieve".', ['documentation']],
  ['Add request logging', 'Log method, path and latency for each request.', ['enhancement']],
  ['Handle unicode in file names', 'Uploads with non-ASCII names fail.', ['bug']],
  ['Document the release process', 'Write down how a release is cut.', ['documentation']],
  ['Speed up cold start', 'Startup takes 4s; profile and trim it.', ['performance']],
  ['Upgrade the linter', 'The linter is two majors behind.', ['chore']],
]

function git(cwd: string, ...args: string[]) {
  execFileSync('git', args, {
    cwd,
    stdio: 'ignore',
    env: { ...process.env, GIT_AUTHOR_NAME: 'e2e', GIT_AUTHOR_EMAIL: 'e2e@example.com', GIT_COMMITTER_NAME: 'e2e', GIT_COMMITTER_EMAIL: 'e2e@example.com' },
  })
}

export function seedFakeGithub() {
  const t = new Date(Date.now() - 3 * 24 * 3600 * 1000)
  const issues = TITLES.map(([title, body, labels], i) => {
    const ts = new Date(t.getTime() + i * 3600 * 1000 * 5).toISOString()
    return {
      number: i + 1, title, body, state: 'open', url: `https://github.com/acme/widgets/issues/${i + 1}`,
      author: ['octocat', 'dana', 'sam'][i % 3], labels, assignees: i % 4 === 0 ? ['dana'] : [],
      comments_count: 0, created_at: ts, updated_at: ts, comments: [],
    }
  })
  const state = {
    repo: { owner: 'acme', name: 'widgets', default_branch: 'main', viewer_login: 'mifal-bot', url: 'https://github.com/acme/widgets' },
    issues, labels: {}, prs: [], reviews: {}, review_comments: {}, next_id: 1000, calls: [],
  }
  fs.mkdirSync(path.dirname(E2E_FAKE_GITHUB), { recursive: true })
  fs.writeFileSync(E2E_FAKE_GITHUB, JSON.stringify(state, null, 2))
}

// Called by e2e/prepare.ts from the webServer command, before the server starts (so wiping is safe).
export default async function globalSetup() {
  fs.rmSync(E2E_PROJECT, { recursive: true, force: true })
  fs.rmSync(E2E_ORIGIN, { recursive: true, force: true })
  fs.rmSync(E2E_AGENT, { force: true })
  fs.mkdirSync(E2E_PROJECT, { recursive: true })

  // A real git repo with a bare origin, so runs can branch, commit and push.
  fs.writeFileSync(path.join(E2E_PROJECT, 'README.md'), '# widgets\n\nA tiny demo project for mifal e2e tests.\n')
  fs.writeFileSync(path.join(E2E_PROJECT, 'package.json'), JSON.stringify({ name: 'widgets', version: '0.0.0', private: true }, null, 2) + '\n')
  git(E2E_PROJECT, 'init', '-b', 'main')
  git(E2E_PROJECT, 'add', '-A')
  git(E2E_PROJECT, 'commit', '-m', 'Initial commit')
  git(os.tmpdir(), 'init', '--bare', '-b', 'main', E2E_ORIGIN)
  git(E2E_PROJECT, 'remote', 'add', 'origin', E2E_ORIGIN)
  git(E2E_PROJECT, 'push', '-u', 'origin', 'main')

  try {
    execFileSync('uv', ['run', 'mifal', 'init', '--project', E2E_PROJECT], {
      cwd: path.resolve(process.cwd(), '../server'),
      stdio: 'ignore',
    })
  } catch {
    // `mifal ui` seeds on startup as well; init here is best effort.
  }

  seedFakeGithub()
  fs.writeFileSync(
    E2E_AGENT,
    `defaults: {delay_s: 0.3, cost_usd: 0.01, turns: 3}
responses:
  - match: {role: coder}
    text: "Implemented the change."
    edits: [{path: "MIFAL_FAKE.md", append: "- {ticket} attempt {attempt}\\n"}]
  - match: {issue: 5, node: "Code review", attempt: 1}
    structured: {verdict: request_changes, summary: "Needs a test", findings: [{severity: blocking, summary: "Add a unit test", file: "src/x.ts", line: 3, fix: "Add a test"}]}
`,
  )
}
