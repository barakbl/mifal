// Realistic fixtures for the run view (unit tests, and handy for local development without a backend).
import type {
  BoardColumn, CheckRunResult, RunDetail, RunEvent, RunRecord, StepDetail, StepRecord, TraceEntry, WorkflowGraph,
  SpecRow, VerdictOutput,
} from '@/lib/api/types'

export const T0 = Date.parse('2026-11-18T10:00:00Z')
export const at = (sec: number) => new Date(T0 + sec * 1000).toISOString()

const node = (id: string, type: string, name: string, extra: object = {}) =>
  ({ id, type, name, position: { x: 0, y: 0 }, ...extra }) as WorkflowGraph['nodes'][number]

export const defaultGraph: WorkflowGraph = {
  schema_version: 1,
  nodes: [
    node('start', 'start', 'Start', { trigger_label: 'mifal:ready' }),
    node('planner', 'agent', 'Planner', { agent: 'agent-planner.md', model: null }),
    node('coder', 'agent', 'Coder', { agent: 'agent-coder.md', model: null }),
    node('tests', 'check', 'Run tests', { check_id: 1 }),
    node('lint', 'check', 'Lint', { check_id: 2 }),
    node('r-sec', 'agent', 'Security review', { agent: 'agent-reviewer.md', model: null }),
    node('r-arch', 'agent', 'Architecture review', { agent: 'agent-reviewer.md', model: null }),
    node('r-test', 'agent', 'Test review', { agent: 'agent-reviewer.md', model: null }),
    node('r-style', 'agent', 'Style review', { agent: 'agent-reviewer.md', model: null }),
    node('join', 'join', 'All reviews'),
    node('end', 'end', 'End', { final_label: 'mifal:done' }),
  ],
  edges: [
    { id: 'e1', source: 'start', target: 'planner', outcome: 'done', label: null, max_retries: null },
    { id: 'e2', source: 'planner', target: 'coder', outcome: 'done', label: null, max_retries: null },
    { id: 'e3', source: 'coder', target: 'tests', outcome: 'done', label: null, max_retries: null },
    { id: 'e4', source: 'tests', target: 'coder', outcome: 'fail', label: null, max_retries: 3 },
    { id: 'e5', source: 'tests', target: 'lint', outcome: 'pass', label: null, max_retries: null },
    { id: 'e6', source: 'join', target: 'coder', outcome: 'fail', label: null, max_retries: 3 },
  ],
}

export const columns: BoardColumn[] = [
  { id: 'backlog', kind: 'backlog', title: 'Backlog', node_ids: [], node_type: null, count: 0 },
  { id: 'ready', kind: 'ready', title: 'Ready', node_ids: [], node_type: null, count: 0 },
  { id: 'node:planner', kind: 'node', title: 'Planner', node_ids: ['planner'], node_type: 'agent', count: 0 },
  { id: 'node:coder', kind: 'node', title: 'Coder', node_ids: ['coder'], node_type: 'agent', count: 0 },
  { id: 'node:tests', kind: 'node', title: 'Run tests', node_ids: ['tests'], node_type: 'check', count: 0 },
  { id: 'node:lint', kind: 'node', title: 'Lint', node_ids: ['lint'], node_type: 'check', count: 0 },
  { id: 'group:join', kind: 'group', title: 'All reviews · 4', node_ids: ['r-sec', 'r-arch', 'r-test', 'r-style'], node_type: 'agent', count: 0 },
  { id: 'done', kind: 'done', title: 'Done', node_ids: [], node_type: null, count: 0 },
  { id: 'failed', kind: 'failed', title: 'Failed', node_ids: [], node_type: null, count: 0 },
]

const zeroTokens = { input: 0, output: 0, cache_read: 0, cache_write: 0 }

interface StepSpec {
  node: string
  start: number
  end: number | null
  status?: StepRecord['status']
  outcome?: StepRecord['outcome']
  attempt?: number
  max?: number | null
  via?: string | null
  parents?: string[]
  group?: string | null
  summary?: string
  verdict?: StepRecord['verdict']
  cost?: number
  files?: Partial<StepRecord['files']>
}

function mkStep(i: number, s: StepSpec): StepRecord {
  const n = defaultGraph.nodes.find((x) => x.id === s.node)!
  const slug = n.name.toLowerCase().replace(/[^a-z0-9]+/g, '-')
  const id = `${String(i).padStart(2, '0')}-${slug}`
  const running = s.end == null
  const isAgent = n.type === 'agent'
  const role = isAgent ? (s.node.startsWith('r-') ? 'reviewer' : s.node === 'planner' ? 'planner' : 'coder') : null
  return {
    schema_version: 1,
    id, index: i, node_id: n.id, node_type: n.type, node_name: n.name,
    agent: isAgent ? 'agent.md' : null, check_id: n.type === 'check' ? 1 : null, check_path: n.type === 'check' ? 'run-tests.sh' : null,
    role, model: isAgent ? 'claude-sonnet-4-5' : null,
    status: s.status ?? (running ? 'running' : 'succeeded'),
    outcome: s.outcome ?? (running ? null : n.type === 'check' || n.type === 'join' ? 'pass' : 'done'),
    attempt: s.attempt ?? 1, max_attempts: s.max ?? null, via_edge: s.via ?? null, parents: s.parents ?? [], group: s.group ?? null,
    started_at: at(s.start), finished_at: s.end == null ? null : at(s.end), duration_ms: s.end == null ? null : (s.end - s.start) * 1000,
    cost_usd: s.cost ?? (isAgent ? 0.12 : 0), tokens: isAgent ? { input: 12400, output: 2100, cache_read: 8000, cache_write: 1500 } : zeroTokens,
    num_turns: isAgent ? 8 : null, summary: s.summary ?? '', verdict: s.verdict ?? null, findings: null, commit: null, check_run_id: null, error: null,
    files: {
      prompt: isAgent ? 'prompt.md' : null, trace: isAgent ? 'trace.jsonl' : null, output: isAgent ? 'output.md' : null,
      verdict: role === 'reviewer' && !running ? 'verdict.json' : null, diff: s.node === 'coder' && !running ? 'diff.patch' : null,
      result: n.type === 'check' ? 'result.json' : null, stdout: n.type === 'check' ? 'stdout.log' : null,
      stderr: n.type === 'check' ? 'stderr.log' : null, ...s.files,
    },
  }
}

/** A default-workflow run, 13 steps, two retry loops, four parallel reviewers, the last coder step running. */
export function buildSteps(): StepRecord[] {
  const g = 'g-reviews'
  const specs: StepSpec[] = [
    { node: 'start', start: 0, end: 0, outcome: 'done' },
    { node: 'planner', start: 1, end: 42, via: 'e1', summary: 'Plan: add pagination to the issues endpoint (3 files).' },
    { node: 'coder', start: 43, end: 190, via: 'e2', attempt: 1, max: 4, summary: 'Implemented cursor pagination and tests.', cost: 0.41 },
    { node: 'tests', start: 191, end: 205, via: 'e3', outcome: 'fail', summary: '3 tests failing in tests/test_issues.py' },
    { node: 'coder', start: 206, end: 280, via: 'e4', attempt: 2, max: 4, summary: 'Fixed off-by-one in the cursor decoding.', cost: 0.22 },
    { node: 'tests', start: 281, end: 296, via: 'e3', outcome: 'pass', summary: '148 passed' },
    { node: 'lint', start: 297, end: 300, via: 'e5', outcome: 'pass', summary: 'No lint errors' },
    { node: 'r-sec', start: 301, end: 340, via: 'e7', group: g, verdict: 'approve', summary: 'approve · no findings' },
    { node: 'r-arch', start: 301, end: 362, via: 'e8', group: g, verdict: 'request_changes', summary: 'changes requested · 1 blocking, 1 should-fix' },
    { node: 'r-test', start: 301, end: 352, via: 'e9', group: g, verdict: 'approve', summary: 'approve · 1 nice-to-have' },
    { node: 'r-style', start: 302, end: 331, via: 'e10', group: g, verdict: 'approve', summary: 'approve · no findings' },
    { node: 'join', start: 362, end: 362, outcome: 'fail', parents: [] },
    { node: 'coder', start: 363, end: null, via: 'e6', attempt: 3, max: 4, summary: '' },
  ]
  const steps = specs.map((s, i) => mkStep(i + 1, s))
  // wire parents (by step id) and join
  const idOf = (i: number) => steps[i - 1].id
  steps[1].parents = [idOf(1)]; steps[2].parents = [idOf(2)]; steps[3].parents = [idOf(3)]; steps[4].parents = [idOf(4)]
  steps[5].parents = [idOf(5)]; steps[6].parents = [idOf(6)]
  for (const i of [8, 9, 10, 11]) steps[i - 1].parents = [idOf(7)]
  steps[11].parents = [idOf(8), idOf(9), idOf(10), idOf(11)]
  steps[12].parents = [idOf(12)]
  // the default graph fixture only declares a few edges; add the rest for the outcome chips
  return steps
}

export function buildRun(over: Partial<RunRecord> = {}, steps: StepRecord[] = buildSteps()): RunDetail {
  const f: WorkflowGraph = {
    ...defaultGraph,
    edges: [
      ...defaultGraph.edges,
      { id: 'e7', source: 'lint', target: 'r-sec', outcome: 'pass', label: null, max_retries: null },
      { id: 'e8', source: 'lint', target: 'r-arch', outcome: 'pass', label: null, max_retries: null },
      { id: 'e9', source: 'lint', target: 'r-test', outcome: 'pass', label: null, max_retries: null },
      { id: 'e10', source: 'lint', target: 'r-style', outcome: 'pass', label: null, max_retries: null },
    ],
  }
  const running = steps.some((s) => s.status === 'running')
  const record: RunRecord = {
    schema_version: 1, ticket: '42', seq: 2, kind: 'issue', status: running ? 'running' : 'succeeded',
    workflow_id: 'default', workflow_version: 1, issue: { number: 42, title: 'Paginate the issues endpoint', url: 'https://github.com/acme/app/issues/42' },
    branch: 'mifal/issue-42', base_branch: 'main', base_sha: 'a1b2c3d', worktree: '/p/.mifal/runtime/42/worktree',
    created_at: at(-5), started_at: at(0), finished_at: running ? null : at(400), duration_ms: running ? null : 400_000,
    cost_usd: 1.37, tokens: { input: 98000, output: 15200, cache_read: 40000, cache_write: 9000 }, steps,
    active: steps.filter((s) => s.status === 'running').map((s) => s.id), frontier: [], joins: {}, retries: { e4: 1, e6: 1 },
    labels: ['mifal:running'], error: null, pr: null, status_comment_id: null, resume_of: null, feedback: null, explore: null,
    limits: { agent_timeout_s: 1200, agent_max_turns: 60, check_timeout_s: 600, run_max_cost_usd: 5, run_max_duration_s: 7200, agent_extensions: 2 },
    ...over,
  }
  return { record, workflow: f, columns, run_dir: '/p/.mifal/runtime/42/runs/2', merge_stages: [] }
}

export function buildFailedRun(): RunDetail {
  const steps = buildSteps().slice(0, 12)
  steps.push({
    ...steps[2], id: '13-coder', index: 13, attempt: 4, max_attempts: 4, status: 'failed', outcome: null, via_edge: 'e6',
    started_at: at(363), finished_at: at(500), duration_ms: 137_000, summary: '',
    error: { reason: 'step_error', message: 'Agent crashed: connection reset', step: '13-coder' },
  })
  return buildRun({
    status: 'failed', finished_at: at(500), duration_ms: 500_000,
    error: { reason: 'retries_exhausted', message: 'All reviews failed 4 times; limit is 3 retries', step: '13-coder' },
  }, steps)
}

export const events: RunEvent[] = [
  { ts: at(-5), type: 'run.created', message: 'Run 2 created', data: {} },
  { ts: at(0), type: 'run.started', message: 'Run started', data: {} },
  { ts: at(1), type: 'label.added', message: 'Added label mifal:running', data: { label: 'mifal:running' } },
  { ts: at(190), type: 'git.commit', message: 'mifal(#42): Coder (step 03)', data: { sha: 'abc1234' } },
  { ts: at(362), type: 'comment.updated', message: 'Updated status comment', data: {} },
  { ts: at(500), type: 'error', message: 'Agent crashed: connection reset', data: {} },
]

export const verdict: VerdictOutput = {
  verdict: 'request_changes',
  summary: 'The pagination works, but the cursor is not validated and one handler bypasses the new helper.',
  findings: [
    { severity: 'blocking', summary: 'Cursor is decoded without validating its signature.', file: 'src/api/issues.py', line: 88, fix: 'Reject malformed cursors with a 400 before decoding.', reviewer: 'Architecture review' },
    { severity: 'should_fix', summary: 'list_comments still returns an unbounded list.', file: 'src/api/comments.py', line: 41, fix: null, reviewer: 'Architecture review' },
    { severity: 'nice_to_have', summary: 'Rename `page_sz` to `page_size`.', file: null, line: null, fix: null, reviewer: null },
  ],
}

export const checkResult: CheckRunResult = {
  status: 'fail', summary: '3 tests failing in tests/test_issues.py', exit_code: 1, duration_ms: 14_200, error: null,
  details: {
    passed: 145, failed: 3, skipped: 0,
    failures: [{ name: 'test_cursor_roundtrip', file: 'tests/test_issues.py', line: 31 }],
    output_tail: 'FAILED tests/test_issues.py::test_cursor_roundtrip\nAssertionError: 41 != 42\n'.repeat(12),
    flaky: false, retry: null,
  },
}

export const diffPatch = `diff --git a/src/api/issues.py b/src/api/issues.py
index 3f2a1b0..9c8d7e6 100644
--- a/src/api/issues.py
+++ b/src/api/issues.py
@@ -80,7 +80,12 @@ def list_issues(cursor: str | None = None):
     items = repo.issues()
-    return items
+    start = decode_cursor(cursor) if cursor else 0
+    page = items[start:start + PAGE_SIZE]
+    return {"items": page, "next": encode_cursor(start + PAGE_SIZE)}
 
 
 def get_issue(n: int):
diff --git a/src/api/cursor.py b/src/api/cursor.py
new file mode 100644
index 0000000..aa11bb2
--- /dev/null
+++ b/src/api/cursor.py
@@ -0,0 +1,4 @@
+import base64
+
+def encode_cursor(n: int) -> str:
+    return base64.urlsafe_b64encode(str(n).encode()).decode()
`

export const trace: TraceEntry[] = (() => {
  const base = { text: null, tool: null, tool_use_id: null, input: null, is_error: null, truncated: false, blob: null, bytes: null, data: null }
  const e = (seq: number, sec: number, o: Partial<TraceEntry> & Pick<TraceEntry, 'kind'>): TraceEntry => ({ ...base, seq, ts: at(363 + sec), ...o })
  return [
    e(0, 0, { kind: 'prompt', text: '# Task\nFix the failing reviews.\n'.repeat(40), bytes: 12_288 }),
    e(1, 1.2, { kind: 'thinking', text: 'The reviewer wants cursor validation. I should look at issues.py first.' }),
    e(2, 3.4, { kind: 'text', text: 'I will start by reading **src/api/issues.py**.' }),
    e(3, 4, { kind: 'tool_use', tool: 'Read', tool_use_id: 'tu1', input: { file_path: 'src/api/issues.py' } }),
    e(4, 4.5, { kind: 'tool_result', tool: 'Read', tool_use_id: 'tu1', text: 'def list_issues(cursor=None):\n    ...' }),
    e(5, 6, { kind: 'tool_use', tool: 'Bash', tool_use_id: 'tu2', input: { command: 'pytest -x tests/test_issues.py', description: 'run tests' } }),
    e(6, 20, { kind: 'tool_result', tool: 'Bash', tool_use_id: 'tu2', text: 'FAILED test_cursor_roundtrip\n'.repeat(5), is_error: true, truncated: true, blob: 'blobs/3.txt', bytes: 55_296 }),
    e(7, 21, { kind: 'tool_use', tool: 'Grep', tool_use_id: 'tu3', input: { pattern: 'decode_cursor', path: 'src' } }),
    e(8, 21.4, { kind: 'tool_result', tool: 'Grep', tool_use_id: 'tu3', text: 'src/api/issues.py:84' }),
    e(9, 22, { kind: 'tool_use', tool: 'Edit', tool_use_id: 'tu4', input: { file_path: 'src/api/issues.py', old_string: 'a', new_string: 'b' } }),
    e(10, 22.2, { kind: 'tool_result', tool: 'Edit', tool_use_id: 'tu4', text: 'File updated' }),
    e(11, 30, { kind: 'error', text: 'Rate limited, retrying' }),
    e(12, 31, { kind: 'result', text: 'end_turn', data: { cost_usd: 0.18, usage: { input: 9000, output: 1200 }, num_turns: 5, stop_reason: 'end_turn' } }),
  ]
})()

export function stepDetail(step: StepRecord, over: Partial<StepDetail> = {}): StepDetail {
  return { step, output: '## Summary\n\n- changed `issues.py`\n- added tests', verdict: null, result: null, diff_files: null, trace_lines: trace.length, ...over }
}

// ---- phase 6: setup, check categories, repair, retro ----

/** start, planner, tests (environment failure, baseline failed), Repair tests, tests (pass, profile), lint (skipped). */
export function buildPhase6Steps(): StepRecord[] {
  const base = buildSteps()
  const [start, planner] = [base[0], base[1]]
  const tests1: StepRecord = {
    ...base[3], id: '03-run-tests', index: 3, parents: [planner.id], status: 'failed', outcome: 'fail',
    check_kind: 'test', check_source: 'profile', failure_category: 'environment',
    baseline: { base_sha: 'abc1234def5678', status: 'fail', summary: 'pytest: command not found', category: 'environment' },
    summary: 'pytest: command not found',
  }
  const repair: StepRecord = {
    ...base[3], id: '04-repair-run-tests', index: 4, node_type: 'repair', node_name: 'Repair Run tests', role: 'repairer', agent: null,
    check_id: null, check_path: null, parents: [tests1.id], outcome: 'done', summary: 'Switched to python -m pytest',
    repair: {
      target: 'tests', applied: true, applied_summary: 'Check command is now python -m pytest -q', check_path: '.mifal/checks/run-tests.sh',
      output: {
        diagnosis_md: 'The `pytest` binary is not on the PATH inside the worktree.', cause: 'check_script', fix: 'check_command',
        command: 'python -m pytest -q', env_needed: ['DATABASE_URL'], verified: true,
        learnings: [{ title: 'Run tests with python -m pytest', body_md: 'x', destination: 'claude_md', section: 'Testing', memory_type: 'project', description: '' }],
      },
    },
    files: { prompt: 'prompt.md', trace: 'trace.jsonl', output: 'output.md', verdict: null, diff: 'diff.patch', result: null, stdout: null, stderr: null },
  }
  const tests2: StepRecord = {
    ...base[5], id: '05-run-tests', index: 5, parents: [repair.id], status: 'succeeded', outcome: 'pass',
    check_kind: 'test', check_source: 'profile', failure_category: null, baseline: null, summary: '148 passed',
  }
  const lint: StepRecord = {
    ...base[6], id: '06-lint', index: 6, parents: [tests2.id], status: 'skipped', outcome: 'pass', duration_ms: 0,
    check_kind: 'lint', check_source: 'generic', summary: 'No lint command in this repo',
    files: { prompt: null, trace: null, output: null, verdict: null, diff: null, result: null, stdout: null, stderr: null },
  }
  return [start, planner, tests1, repair, tests2, lint].map((s, i) => ({ ...s, index: i + 1 }))
}

export function buildPhase6Run(over: Partial<RunRecord> = {}): RunDetail {
  return buildRun({
    status: 'succeeded', finished_at: at(400), duration_ms: 400_000, base_branch: 'main', repairs: { tests: 1 },
    setup: { status: 'pass', command: 'npm ci', exit_code: 0, started_at: at(0), duration_ms: 12_000, log: 'setup.log', summary: 'Installed' },
    retro: { status: 'succeeded', cost_usd: 0.02, items: ['k1', 'k2'], error: null, finished_at: at(420) },
    ...over,
  }, buildPhase6Steps())
}

/** #606: the Spec review's table */
export const specRows: SpecRow[] = [
  { requirement: 'R1', verdict: 'met', evidence: ['src/inbox.tsx:42', 'e2e: inbox empty state'], why: 'The empty state is built and tested.' },
  { requirement: 'R2', verdict: 'partial', evidence: ['src/inbox.tsx:88'], why: 'Bulk undo works, the toast does not name the count.' },
  { requirement: 'R3', verdict: 'missing', evidence: [], why: 'No built screenshot for this requirement.' },
  { requirement: 'R4', verdict: 'cant_verify', evidence: [], why: 'Needs a screenshot of the error state.' },
]
