import type { KnowledgeItem, KnowledgeView, RepoProfile, RepoProfileView, VerifiedCommand } from '@/lib/api/types'

export function item(over: Partial<KnowledgeItem> = {}): KnowledgeItem {
  return {
    schema_version: 1, id: 'k1', kind: 'learning', title: 'Run tests with uv', body_md: 'Use `uv run pytest`, not bare **pytest**.',
    suggested_destination: 'claude_md', destination: 'claude_md', section: 'Testing', memory_type: 'project', name: 'tests-uv',
    description: 'tests', status: 'pending', created_at: '2026-11-22T10:00:00Z', decided_at: null, applied_at: null, applied_ref: null,
    pr: null, error: null, source: { ticket: '174', seq: 1, step: '05-coder', node_name: 'Coder', issue_title: 'Fix it' }, ...over,
  }
}

export function view(items: KnowledgeItem[], over: Partial<KnowledgeView> = {}): KnowledgeView {
  return {
    items,
    counts: { pending: items.filter((i) => i.status === 'pending').length, approved: items.filter((i) => i.status === 'approved').length, applied: 0 },
    claude_md_exists: true, claude_md_pr: null, memory_dir: '/home/me/.claude/projects/-x/memory', repo_public: false, ...over,
  }
}

export function cmd(kind: VerifiedCommand['kind'], over: Partial<VerifiedCommand> = {}): VerifiedCommand {
  return {
    kind, command: kind === 'install' ? 'uv sync' : `uv run ${kind}`, status: 'pass', exit_code: 0, duration_ms: 4200, output_tail: '',
    check_path: kind === 'install' ? null : `${kind}.sh`, confidence: 'high', note: '', ...over,
  }
}

export function profile(over: Partial<RepoProfile> = {}): RepoProfile {
  return {
    schema_version: 1, status: 'verified', verified_at: '2026-11-22T09:00:00Z', base_branch: 'main', base_sha: 'abcdef1234567890', setup_files: [],
    setup_fingerprint: 'x', install: cmd('install'), commands: { test: cmd('test'), lint: cmd('lint', { status: 'fail', exit_code: 1, output_tail: 'E501 line too long' }) },
    env: [{ name: 'DATABASE_URL', purpose: 'db', required_for: ['test'], secret: true }, { name: 'DEBUG', purpose: '', required_for: ['agents'], secret: false }],
    explore_run: null, ...over,
  }
}

export function profileView(over: Partial<RepoProfileView> = {}): RepoProfileView {
  return { profile: profile(), stale: false, checked_at: '2026-11-22T09:30:00Z', verifying: false, explore_run: null, ...over }
}
