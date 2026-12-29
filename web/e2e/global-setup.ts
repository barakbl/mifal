import fs from 'node:fs'
import path from 'node:path'
import { execFileSync } from 'node:child_process'
import { TOGGLES_DIR, VIEWER, e2eConfig } from './e2e-config.ts'

// Ports and folders (#1348): a run's own block (MIFAL_PORT_BASE, MIFAL_TEST_TMP) or the phone shots' (PHONE_AUDIT_PORT /
// PHONE_AUDIT_ROOT, docs/phone-audit.md), so the e2e suite never collides with another run; see e2e-config.ts.
const CONFIG = e2eConfig()
export const E2E_PORT = CONFIG.port
/** The fake toggle service (server/tests/fake_toggle_service.py) beta's prod config points at (toggles.spec.ts). */
export const E2E_TOGGLES_PORT = CONFIG.togglesPort
/** Inside E2E_ROOT (in its `toggles/` folder, which the wipe below keeps), so a second run has its own. */
export const E2E_TOGGLES_DB = CONFIG.togglesDb
/** Must match ADMIN_TOKEN in server/tests/fake_toggle_service.py; reaches the server through its environment only. */
export const E2E_TOGGLES_TOKEN = 'fake-admin-token-0123456789abcdef'
/** Everything the e2e run owns lives here (wiped by prepare.ts before the server starts). */
export const E2E_ROOT = CONFIG.root
export const E2E_HOME = path.join(E2E_ROOT, 'home')
export const E2E_AGENT = path.join(E2E_ROOT, 'agent.yaml')
/** The Claude config dir of the e2e server (memory notes land here, never in the real ~/.claude). */
export const E2E_CLAUDE_DIR = path.join(E2E_ROOT, 'claude')
/** The brain vault of the e2e server (never the real one). */
export const E2E_BRAIN_DIR = path.join(E2E_ROOT, 'brain')

export interface E2ERepo { id: string; name: string; dir: string; origin: string; owner: string; repoName: string; slug: string; fakeGithub: string }
function repoDef(id: string, owner: string, repoName: string): E2ERepo {
  const dir = path.join(E2E_ROOT, 'repos', id)
  return { id, name: id, dir, origin: path.join(E2E_ROOT, 'origins', `${id}.git`), owner, repoName, slug: `${owner}/${repoName}`, fakeGithub: path.join(dir, '.mifal', 'runtime', 'fake-github.json') }
}
/** Registered at startup. alpha = acme/widgets (issues 1-22), beta = globex/gadgets (issues 1-8). */
export const ALPHA = repoDef('alpha', 'acme', 'widgets')
export const BETA = repoDef('beta', 'globex', 'gadgets')
/** Git repos that are NOT registered; specs add/rename/remove them. gamma: add-repo test; delta/epsilon: settings tests. */
export const GAMMA = repoDef('gamma', 'initech', 'gizmos')
export const DELTA = repoDef('delta', 'umbrella', 'deltas')
export const EPSILON = repoDef('epsilon', 'hooli', 'epsilons')
/**
 * Phase 6 (docs/repo-knowledge.md): pyproject repos shaped like eifo#174, registered at startup. Their test check
 * dies with `ImportError while loading conftest … No module named 'zeta_core'` (pytest exit 4), on the base commit too.
 * zeta = phase6.spec.ts (desktop, serial), eta = mobile-phase6.spec.ts. Both have a `.env` (names for the allow-list),
 * a seeded brain with a pending diff and a public fake GitHub repo (the "This repo is public" warning).
 */
export const ZETA = repoDef('zeta', 'initrode', 'zeta-svc')
export const ETA = repoDef('eta', 'vandelay', 'eta-svc')
/** prod-verify.spec.ts creates and registers it itself (like gamma): a repo with a fake `.mifal/prod/deploy.sh`. */
export const THETA = repoDef('theta', 'umbrella', 'prod-svc')
/** stacked-umbrella.spec.ts creates and registers it itself (like theta): an umbrella (#1) with a three-ticket chain (#2-#4). */
export const IOTA = repoDef('iota', 'stackco', 'stacks')
export const E2E_FAKE_GITHUB = ALPHA.fakeGithub

/**
 * The server is shared by every spec and `fullyParallel` is on, so specs must not touch each other's issues.
 * Issue ownership in alpha (fake GitHub issues 1-22):
 *   board.spec.ts            1-6   (desktop project: 1-3, mobile project: 4-6)
 *   runs specs               7-9
 *   onboarding / settings    10-12
 *   isolation / overview     13-16 (#16 is put in the Backlog by dependencies.spec.ts: blocked by #12; isolation claims #13 and beta #2)
 *   touch-targets.spec.ts    140 (mobile; a fake run for the run-page audit)
 *   phase5.spec.ts           17-21 (desktop), mobile-review.spec.ts 22 (mobile): titles carry the fake agent's
 *                            markers ([fake:ask], [fake:research], [fake:noop], [fake:risk:high])
 *   dashboard.spec.ts        151, 152 (added by the spec to alpha and eta)
 *   dashboard, design-studio and review-card use their own number per retry: base + 1000 x retry (`ownIssue`), so the retry does
 *   not meet the first try's run or PR (a 409). The agent script below carries 1060 and 1070 for that. The other specs that
 *   start a run (isolation, touch-targets, overview, ...) still reuse their number on a retry.
 *   design-studio.spec.ts    60    (added to the fake GitHub by the spec itself, not seeded here)
 *   design-publish.spec.ts   62    (added by the spec itself: a design built on the fake agent, then published)
 *   review-card.spec.ts      70    (added by the spec itself: a ticket whose Coder says a criterion does not apply: the "not done" gate parks it)
 *   backlog-setting.spec.ts  65    (added by the spec itself and never claimed: it must show on a board that claims nothing; phone-seed.ts owns 70-89)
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
  ['Add retry to the sync job', 'The sync job gives up after the first failure.', ['enhancement']],
  ['Show build time in the footer', 'Display when the app was built.', ['ui']],
  ['Cache the issue list', 'Avoid refetching the list on every navigation.', ['performance']],
  ['Drop Node 18 support', 'Node 18 is end of life.', ['chore']],
  ['Pick a date format for exports [fake:ask]', 'Exports print dates in three different formats.', ['enhancement']],
  ['Investigate the flaky payments provider [fake:research]', 'Checkout fails now and then with a 502 from the provider.', ['bug']],
  ['Tidy the config module [fake:noop]', 'Somebody said the config module is messy.', ['chore']],
  ['Rewrite the billing migration [fake:risk:high]', 'The billing migration locks the table for minutes.', ['bug']],
  ['Drop the legacy export flag [fake:ask]', 'The `--legacy-export` flag may already be gone.', ['chore']],
  ['Choose a currency format [fake:ask]', 'Prices show raw cents in some views.', ['ui']],
]

function git(cwd: string, ...args: string[]) {
  execFileSync('git', args, {
    cwd,
    stdio: 'ignore',
    env: { ...process.env, GIT_AUTHOR_NAME: 'e2e', GIT_AUTHOR_EMAIL: 'e2e@example.com', GIT_COMMITTER_NAME: 'e2e', GIT_COMMITTER_EMAIL: 'e2e@example.com' },
  })
}

export const BETA_TITLES: [string, string, string[]][] = [
  ['Gadget list is empty after login', 'Fresh sessions render no gadgets until a reload.', ['bug']],
  ['Add gadget tagging', 'Let users tag gadgets and filter by tag.', ['enhancement']],
  ['Support bulk delete', 'Select many gadgets and delete them at once.', ['enhancement', 'ui']],
  ['Typo in the onboarding tour', 'Step 3 says "gagdet".', ['documentation']],
  ['Throttle the search box', 'Every keystroke triggers a request.', ['performance']],
  ['Gadget icons are blurry on retina', 'Use SVG icons.', ['ui']],
  ['Move config to TOML', 'YAML anchors confuse people.', ['chore']],
  ['Expose a /health endpoint', 'For the load balancer.', ['enhancement']],
]

function fakeState(r: E2ERepo, titles: [string, string, string[]][]) {
  const t = new Date(Date.now() - 3 * 24 * 3600 * 1000)
  const issues = titles.map(([title, body, labels], i) => {
    // issues past #16 (phase 5) are dated before #1, so they sort below the older specs' cards in the Backlog
    const ts = new Date(t.getTime() + (i < 16 ? i * 5 : i - 30) * 3600 * 1000).toISOString()
    return {
      number: i + 1, title, body, state: 'open', url: `https://github.com/${r.slug}/issues/${i + 1}`,
      author: VIEWER, // the account mifal runs as: a ticket of another author asks for the owner's OK (docs/security.md)
      labels, assignees: i % 4 === 0 ? ['dana'] : [],
      comments_count: 0, created_at: ts, updated_at: ts, comments: [],
    }
  })
  return {
    repo: { owner: r.owner, name: r.repoName, default_branch: 'main', viewer_login: VIEWER, url: `https://github.com/${r.slug}` },
    issues, labels: {}, prs: [], reviews: {}, review_comments: {}, next_id: 1000, calls: [],
    // alpha's #16 (Drop Node 18 support) is blocked by #12 (Upgrade the linter)
    blocked_by: r === ALPHA ? { 16: [12] } : {},
  }
}

/** Per-repo fake GitHub state (`<repo>/.mifal/runtime/fake-github.json`; MIFAL_FAKE_GITHUB must stay unset). */
export function seedFakeGithub(r: E2ERepo = ALPHA, titles: [string, string, string[]][] = TITLES) {
  fs.mkdirSync(path.dirname(r.fakeGithub), { recursive: true })
  fs.writeFileSync(r.fakeGithub, JSON.stringify(fakeState(r, titles), null, 2))
}

/** A real git repo with its own bare origin whose URL names the repo's GitHub slug. */
export function makeRepo(r: E2ERepo, readme: string, githubRemote = false) {
  fs.mkdirSync(r.dir, { recursive: true })
  fs.writeFileSync(path.join(r.dir, 'README.md'), readme)
  fs.writeFileSync(path.join(r.dir, 'package.json'), JSON.stringify({ name: r.repoName, version: '0.0.0', private: true }, null, 2) + '\n')
  git(r.dir, 'init', '-b', 'main')
  git(r.dir, 'add', '-A')
  git(r.dir, 'commit', '-m', 'Initial commit')
  git(E2E_ROOT, 'init', '--bare', '-b', 'main', r.origin)
  git(r.dir, 'remote', 'add', 'origin', r.origin)
  git(r.dir, 'push', '-u', 'origin', 'main')
  // GitHub-looking remote for repos that are only inspected, never run (the fake GitHub is per repo)
  if (githubRemote) git(r.dir, 'remote', 'set-url', 'origin', `https://github.com/${r.slug}.git`)
}

/** Issues of the phase-6 repos; titles steer the fake agent ([fake:repair:<cmd>], [fake:learn]). */
export const P6_TITLES: [string, string, string[]][] = [
  ['Add the CSV import', 'The import button is missing.', ['enhancement']], // 1: environment review → Retry, Close
  ['Add the CSV export [fake:repair:true] [fake:learn]', 'Export the current view.', ['enhancement']], // 2: repaired → PR, retro
  ['Show the build time [fake:repair:true]', 'In the footer.', ['ui']], // 3: after Re-verify: setup row, profile checks
  ['Paginate the table', 'Past 500 rows.', ['enhancement']], // 4: spare
]

/** what pytest printed in eifo#174 (exit code 4: usage error, no test result line) */
const EIFO_SHIM = `#!/usr/bin/env bash
echo "ImportError while loading conftest '$PWD/tests/conftest.py'." >&2
echo "tests/conftest.py:3: in <module>" >&2
echo "    from zeta_core.settings import get_settings" >&2
echo "E   ModuleNotFoundError: No module named 'zeta_core'" >&2
exit 4
`

/** A pyproject repo (no package.json) whose tests fail like eifo#174. */
function makePyRepo(r: E2ERepo) {
  fs.mkdirSync(path.join(r.dir, 'tests'), { recursive: true })
  fs.writeFileSync(path.join(r.dir, 'README.md'), `# ${r.repoName}\n\nA Python service (phase 6 e2e).\n`)
  fs.writeFileSync(path.join(r.dir, 'pyproject.toml'), `[project]\nname = "${r.repoName}"\nversion = "0.1.0"\n`)
  fs.writeFileSync(path.join(r.dir, 'tests', 'conftest.py'), 'from zeta_core.settings import get_settings  # noqa\n')
  fs.writeFileSync(path.join(r.dir, 'pytest-shim.sh'), EIFO_SHIM, { mode: 0o755 })
  fs.writeFileSync(path.join(r.dir, '.env.example'), 'ZETA_API_TOKEN=\nZETA_DB_URL=\n')
  fs.writeFileSync(path.join(r.dir, '.gitignore'), '.env\n')
  git(r.dir, 'init', '-b', 'main')
  git(r.dir, 'add', '-A')
  git(r.dir, 'commit', '-m', 'Initial commit')
  git(E2E_ROOT, 'init', '--bare', '-b', 'main', r.origin)
  git(r.dir, 'remote', 'add', 'origin', r.origin)
  git(r.dir, 'push', '-u', 'origin', 'main')
  // the main checkout's .env (never committed): names feed the allow-list, values never leave the server
  fs.writeFileSync(path.join(r.dir, '.env'), 'ZETA_API_TOKEN=e2e-fake-token-0123456789\nZETA_DB_URL=sqlite:///tmp/zeta.db\nLOCAL_ONLY=1\n')
  seedFakeGithub(r, P6_TITLES)
  const state = JSON.parse(fs.readFileSync(r.fakeGithub, 'utf8'))
  state.repo.visibility = 'public'
  fs.writeFileSync(r.fakeGithub, JSON.stringify(state, null, 2))
}

// Called by e2e/prepare.ts from the webServer command, before the server starts (so wiping is safe).
export default async function globalSetup() {
  // the toggle service starts beside this script and keeps its database in `toggles/`: the wipe leaves that folder
  for (const entry of fs.existsSync(E2E_ROOT) ? fs.readdirSync(E2E_ROOT) : []) {
    if (entry !== TOGGLES_DIR) fs.rmSync(path.join(E2E_ROOT, entry), { recursive: true, force: true })
  }
  fs.mkdirSync(path.join(E2E_ROOT, 'repos'), { recursive: true })
  fs.mkdirSync(path.join(E2E_ROOT, 'origins'), { recursive: true })
  fs.mkdirSync(E2E_HOME, { recursive: true })

  makeRepo(ALPHA, '# widgets\n\nA tiny demo project for mifal e2e tests.\n')
  makeRepo(BETA, '# gadgets\n\nThe second demo project.\n')
  makeRepo(GAMMA, '# gizmos\n\nNot registered until a test adds it.\n', true)
  makeRepo(DELTA, '# deltas\n', true)
  makeRepo(EPSILON, '# epsilons\n', true)
  seedFakeGithub(ALPHA, TITLES)
  seedFakeGithub(BETA, BETA_TITLES)
  seedFakeGithub(GAMMA, BETA_TITLES)
  seedFakeGithub(DELTA, BETA_TITLES)
  seedFakeGithub(EPSILON, BETA_TITLES)

  const server = path.resolve(process.cwd(), '../server')
  const env = { ...process.env, MIFAL_FAKE: '1', MIFAL_HOME: E2E_HOME, MIFAL_CLAUDE_DIR: E2E_CLAUDE_DIR, MIFAL_BRAIN_DIR: E2E_BRAIN_DIR }
  const addRepo = (r: E2ERepo) => {
    execFileSync('uv', ['run', 'mifal', 'repo', 'add', r.dir, '--id', r.id, '--no-explore', '--home', E2E_HOME], { cwd: server, stdio: 'inherit', env })
    // The origin is a local bare repo (so runs can push), which carries no GitHub slug: name it as an override.
    fs.appendFileSync(path.join(r.dir, '.mifal', 'config.yaml'), `runtime:\n  repo: ${r.slug}\n`)
  }
  const py = (code: string, ...args: string[]) => execFileSync('uv', ['run', 'python', '-c', code, ...args], { cwd: server, stdio: 'inherit', env })

  // `mifal repo add` seeds workflow `default` (Development, dev, v1) and activates it.
  addRepo(ALPHA)
  addRepo(BETA)
  // No self-update check (#1441): with `notify` the server compares HEAD with origin/main, and the UpdateBanner then shows above
  // every page whenever main has moved since the run's commit, so the page content (and the phone audit) depended on the clock.
  py(
    `import sys,pathlib
from mifal.home import load_global_settings, save_global_settings
h=pathlib.Path(sys.argv[1])
s=load_global_settings(h)
save_global_settings(h, s.model_copy(update={'self_update':'off'}))`,
    E2E_HOME,
  )
  // beta has a prod: its toggles live on the fake service; the token comes from the server's environment
  fs.mkdirSync(path.join(BETA.dir, '.mifal', 'prod'), { recursive: true })
  fs.writeFileSync(
    path.join(BETA.dir, '.mifal', 'prod', 'prod.yaml'),
    `toggles:\n  base_url: http://127.0.0.1:${E2E_TOGGLES_PORT}\n  admin_token_env: MIFAL_TOGGLES_E2E_ADMIN_TOKEN\n`,
  )

  // alpha gets a second active workflow (custom type `security`, its own trigger label) so two boards exist.
  // The type is a row in the home DB (the server is not up yet); the workflow is plain files (docs/workflows.md §2).
  py(
    `import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute("INSERT OR REPLACE INTO workflow_types(id,name,icon,color,builtin,created_at) VALUES('security','Security','shield','red',0,datetime('now'))"); c.commit()`,
    path.join(E2E_HOME, 'mifal.db'),
  )
  py(
    `import sys,yaml,datetime,pathlib
root=pathlib.Path(sys.argv[1])/'.mifal'/'workflows'
v=yaml.safe_load((root/'default'/'versions'/'v1.yaml').read_text())
for n in v['graph']['nodes']:
    if n['type']=='start': n['trigger_label']='mifal:security'
now=datetime.datetime.now(datetime.timezone.utc).isoformat()
d=root/'security'; (d/'versions').mkdir(parents=True)
(d/'workflow.yaml').write_text(yaml.safe_dump({'id':'security','name':'Security','description':'Audit issues for security problems','type':'security','created_at':now,'active_version':1,'filter_labels':[]},sort_keys=False))
v.update({'created_at':now,'note':'Created by the e2e setup'})
(d/'versions'/'v1.yaml').write_text(yaml.safe_dump(v,sort_keys=False))`,
    ALPHA.dir,
  )

  // phase 6: zeta and eta. The generic test check (run-tests.sh, source "generic" as in eifo#174) runs the failing
  // shim; lint passes. Each repo's brain starts with a pending diff of three notes (a gotcha, a team convention, a decision).
  for (const r of [ZETA, ETA]) {
    makePyRepo(r)
    addRepo(r)
    py(
      `import sys,pathlib
from mifal.config import load_project
from mifal.explorer import check_script
from mifal import brain
root=pathlib.Path(sys.argv[1]); p=load_project(root)
for name,kind,cmd in (('run-tests.sh','test','bash pytest-shim.sh'),('lint.sh','lint','true')):
    f=p.checks_dir/name; f.write_text(check_script(kind,cmd,root.name)); f.chmod(0o755)
repo=sys.argv[2]
v=brain.Vault(brain.brain_dir()).ensure()
wt=v.ensure_pending()
def note(rel,typ,title,body,team=False):
    f=wt/'repos'/repo/rel; f.parent.mkdir(parents=True,exist_ok=True)
    f.write_text(brain.make_note({'type':typ,'repos':[repo],'sources':[],'verified':'2026-11-22','updated':'2026-11-22','team':team},'# '+title+'\\n\\n'+body+'\\n'))
note('gotchas/deploys-go-through-staging.md','gotcha','Deploys go through the staging host','Deploy with \`make deploy\` from the **staging** box; never from a laptop. See [[run-the-tests-with-uv]].')
note('conventions/run-the-tests-with-uv.md','convention','Run the tests with uv','Use \`uv run pytest -q\`: a bare \`python3 -m pytest\` cannot import the package.',True)
note('decisions/ask-before-touching-production-data.md','decision','Ask before touching production data','The prod database is shared; ask first.')
v.commit_pending('seed')`,
      r.dir,
      r.slug,
    )
  }

  fs.writeFileSync(
    E2E_AGENT,
    `defaults: {delay_s: 0.3, cost_usd: 0.01, turns: 3}
responses:
  - match: {issue: 60}
  - match: {issue: 61}
  - match: {issue: 62}
  - match: {issue: 1060}
  - match: {issue: 19, role: coder, attempt: 1}
    text: "Nothing to change: the config module is already tidy."
    edits: []
  - match: {issue: 70, role: coder}
    text: "Done.\\n\\nAcceptance criterion 2 doesn't apply to this ticket."
    edits: [{path: "MIFAL_FAKE.md", append: "- {ticket} attempt {attempt}\\n"}]
  - match: {issue: 1070, role: coder}
    text: "Done.\\n\\nAcceptance criterion 2 doesn't apply to this ticket."
    edits: [{path: "MIFAL_FAKE.md", append: "- {ticket} attempt {attempt}\\n"}]
  - match: {role: coder}
    text: "Implemented the change."
    edits: [{path: "MIFAL_FAKE.md", append: "- {ticket} attempt {attempt}\\n"}]
  - match: {issue: 5, node: "Code review", attempt: 1}
    structured: {verdict: request_changes, summary: "Needs a test", findings: [{severity: blocking, summary: "Add a unit test", file: "src/x.ts", line: 3, fix: "Add a test"}]}
`,
  )
}
