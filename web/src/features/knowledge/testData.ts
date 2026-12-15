import type { BrainMap, BrainMapNote, BrainNote, BrainPendingNote, BrainView, RepoProfile, RepoProfileView, VerifiedCommand } from '@/lib/api/types'

export function pnote(over: Partial<BrainPendingNote> = {}): BrainPendingNote {
  return {
    id: 'repos/acme/widgets/gotchas/uv', path: 'repos/acme/widgets/gotchas/uv.md', change: 'added', title: 'Run tests with uv', type: 'gotcha',
    team: false, diff: '--- /dev/null\n+++ b/repos/acme/widgets/gotchas/uv.md\n@@ -0,0 +1,2 @@\n+# Run tests with uv\n+Use `uv run pytest`.\n', body_md: '# Run tests with uv',
    why: 'Tests failed on a fresh checkout because the wrong Python was used.', solves: 'Anyone running the tests gets the right setup first time.', ...over,
  }
}

export function bnote(over: Partial<BrainNote> = {}): BrainNote {
  return {
    id: 'repos/acme/widgets/gotchas/uv', path: 'repos/acme/widgets/gotchas/uv.md', title: 'Run tests with uv', type: 'gotcha', repos: ['acme/widgets'],
    sources: [], verified: '2026-11-01', updated: '2026-11-01', team: false, summary: 'Use uv run pytest.', backlinks: 1, stale: false,
    shown: 0, inlined: 0, opened: 0, cited: 0, last_used: null,
    obsidian_url: 'obsidian://open?path=%2Fvault%2Frepos%2Facme%2Fwidgets%2Fgotchas%2Fuv.md', ...over,
  }
}

export function view(notes: BrainPendingNote[], over: Partial<BrainView> = {}): BrainView {
  return {
    brain_dir: '/vault', pending: { branch: notes.length ? 'pending' : null, base: 'main', notes, created_at: '2026-11-22T10:00:00Z', updating: false, error: null },
    notes: [], raw_waiting: 0, lint: [], ...over,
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
    explore_run: null, setup_note: '', setup_note_at: null, parts: [], coverage_notice: null, pending_check_updates: [], ...over,
  }
}

export function profileView(over: Partial<RepoProfileView> = {}): RepoProfileView {
  return { profile: profile(), stale: false, checked_at: '2026-11-22T09:30:00Z', verifying: false, explore_run: null, ...over }
}

export function mapNote(over: Partial<BrainMapNote> = {}): BrainMapNote {
  return { ...bnote(), cluster: 'gotcha', is_hub: false, is_topic: false, health: [], ...over }
}

export function brainMap(notes: BrainMapNote[], over: Partial<BrainMap> = {}): BrainMap {
  return { repo: 'acme/widgets', notes, links: [], positions: {}, ...over }
}
