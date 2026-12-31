import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { toast } from 'sonner'
import { api, HttpError } from '@/lib/api/client'
import type { BrainView } from '@/lib/api/types'
import KnowledgePage from './KnowledgePage'
import { bnote, pnote, profileView, view } from './testData'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))
vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      listRepos: vi.fn(), getBrain: vi.fn(), getBrainMap: vi.fn(), putBrainMapPositions: vi.fn(), approveBrain: vi.fn(), rejectBrain: vi.fn(), removeAutoMerged: vi.fn(), letInDropped: vi.fn(), updateBrain: vi.fn(), getRetiredNotes: vi.fn(), restoreNote: vi.fn(), keepCandidate: vi.fn(), dropCandidate: vi.fn(),
      getProfile: vi.fn(), listEnvCandidates: vi.fn(), openClaudeMdPr: vi.fn(), explore: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const UV = pnote()
const DEPLOY = pnote({ id: 'repos/acme/widgets/gotchas/deploy', path: 'repos/acme/widgets/gotchas/deploy.md', title: 'Deploys use staging', change: 'modified', team: true })

function renderPage(v: BrainView) {
  m.getBrain.mockResolvedValue(v)
  return renderApp(<KnowledgePage />, { path: '/r/widgets/knowledge', route: '/r/:repo/knowledge' })
}

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue(makeList([makeRepo()]))
  m.getProfile.mockResolvedValue(profileView())
  m.listEnvCandidates.mockResolvedValue([])
})

const STATS = { proposed: 12, dropped: 3, candidates: 4, expired: 1, notes: 5 }

describe('Knowledge page: one brain vault (#715)', () => {
  it('shows the vault path and, when the doctor check fails, a banner with its message', async () => {
    renderPage(view([], { vault_problem: 'a second brain vault at /old has 3 note(s) the live vault /vault lacks. Fix: mifal brain import-vault /old' }))
    expect(await screen.findByTestId('vault-problem')).toHaveTextContent('mifal brain import-vault /old')
    expect(screen.getByTestId('brain-dir')).toHaveTextContent('/vault')
  })

  it('has no banner when the check passes', async () => {
    renderPage(view([], { vault_problem: null }))
    expect(await screen.findByTestId('brain-dir')).toBeInTheDocument()
    expect(screen.queryByTestId('vault-problem')).toBeNull()
  })
})

describe('Knowledge page: evidence and the learning counter (mifal-153-brain-evidence)', () => {
  const EVIDENCED = pnote({ trigger: 'observation', runs: 2, evidence: ['server/app.py:42', '`uv run pytest` → 3 passed', '04-coder'] })

  it('shows the trigger, the evidence as links and how many runs saw it', async () => {
    renderPage(view([EVIDENCED], { learning_stats: STATS }))
    const card = await screen.findByTestId(`pending-${EVIDENCED.id}`)
    expect(within(card).getByTestId('note-why')).toBeInTheDocument()
    expect(within(card).getByTestId('note-trigger')).toHaveTextContent('Seen in more than one run')
    const ev = within(card).getByTestId('note-evidence')
    const link = within(ev).getByRole('link', { name: /server\/app\.py:42/ })
    expect(link).toHaveAttribute('href', 'https://github.com/acme/widgets/blob/HEAD/server/app.py#L42')
    expect(within(ev).getByText('`uv run pytest` → 3 passed').closest('a')).toBeNull() // a command is text, not a link
    expect(within(ev).getByText('04-coder')).toBeInTheDocument()
    expect(within(card).getByTestId('note-runs')).toHaveTextContent('Seen in2 runs')
  })

  it('says "1 run" and still renders a note without any evidence', async () => {
    const one = pnote({ id: 'repos/acme/widgets/gotchas/one', path: 'repos/acme/widgets/gotchas/one.md', trigger: 'failure', runs: 1, evidence: ['01-tests'] })
    const old = pnote({ id: 'repos/acme/widgets/gotchas/old', path: 'repos/acme/widgets/gotchas/old.md', title: 'Old style' })
    renderPage(view([one, old], { learning_stats: STATS }))
    expect(within(await screen.findByTestId(`pending-${one.id}`)).getByTestId('note-runs')).toHaveTextContent('1 run')
    const o = screen.getByTestId(`pending-${old.id}`)
    expect(within(o).getByTestId('note-why')).toBeInTheDocument()
    expect(within(o).queryByTestId('note-evidence')).toBeNull()
    expect(within(o).queryByTestId('note-trigger')).toBeNull()
  })

  it('shows the 30-day counter', async () => {
    renderPage(view([EVIDENCED], { learning_stats: STATS }))
    const c = await screen.findByTestId('learning-stats')
    expect(within(c).getByTestId('learning-stat-proposed')).toHaveTextContent('12proposed')
    expect(within(c).getByTestId('learning-stat-dropped')).toHaveTextContent('3dropped')
    expect(within(c).getByTestId('learning-stat-candidates')).toHaveTextContent('4waiting for a second run')
    expect(within(c).getByTestId('learning-stat-expired')).toHaveTextContent('1expired')
    expect(within(c).getByTestId('learning-stat-notes')).toHaveTextContent('5sent to the librarian')
  })

  it('shows none of it while the toggle is off (no learning_stats)', async () => {
    renderPage(view([EVIDENCED]))
    const card = await screen.findByTestId(`pending-${EVIDENCED.id}`)
    expect(screen.queryByTestId('learning-stats')).toBeNull()
    expect(within(card).queryByTestId('note-evidence')).toBeNull()
    expect(within(card).queryByTestId('note-runs')).toBeNull()
  })

  it('never links an evidence path that leaves the repo', async () => {
    const sneaky = pnote({ trigger: 'failure', runs: 1, evidence: ['../outside.py:1', '/abs/path.py:1'] })
    renderPage(view([sneaky], { learning_stats: STATS }))
    const ev = await screen.findByTestId('note-evidence')
    expect(within(ev).queryAllByRole('link')).toHaveLength(0)
  })
})

describe('Knowledge page: seen once and why learnings were dropped', () => {
  const CAND = { id: 'c-1', title: 'BSD sed on macOS', body_md: 'b', kind: 'environment', first_seen: '2026-12-01T00:00:00Z', expires_at: new Date(Date.now() + 10 * 86_400_000).toISOString() }

  it('lists the candidates with their expiry date; Keep and Drop call the API', async () => {
    renderPage(view([], { learning_stats: STATS, candidates: [CAND] }))
    m.keepCandidate.mockResolvedValue(view([], { learning_stats: STATS, candidates: [] }))
    m.dropCandidate.mockResolvedValue(view([], { learning_stats: STATS, candidates: [] }))
    const row = await screen.findByTestId('candidate')
    expect(row).toHaveTextContent('BSD sed on macOS')
    expect(row.querySelector('time')).toHaveAttribute('datetime', CAND.expires_at)
    expect(row.querySelector('time')).toHaveTextContent(/\(in \d+ days?\)|\(today\)/)
    await userEvent.click(within(row).getByTestId('candidate-keep'))
    await waitFor(() => expect(m.keepCandidate).toHaveBeenCalledWith('widgets', 'c-1'))
    await userEvent.click(within(row).getByTestId('candidate-drop'))
    await waitFor(() => expect(m.dropCandidate).toHaveBeenCalledWith('widgets', 'c-1'))
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Dropped “BSD sed on macOS”', expect.anything()))
  })

  it('says how many more runs and which date a candidate expires after', async () => {
    renderPage(view([], { learning_stats: STATS, candidates: [{ ...CAND, runs_left: 14 }, { ...CAND, id: 'c-2', title: 'Two', runs_left: 1 }, { ...CAND, id: 'c-3', title: 'Three', runs_left: 0 }] }))
    const rows = await screen.findAllByTestId('candidate-expiry')
    expect(rows[0]).toHaveTextContent(/expires after 14 more runs, not before/)
    expect(rows[1]).toHaveTextContent(/expires after 1 more run, not before/)
    expect(rows[2]).toHaveTextContent(/expires \d/)
    expect(rows[2]).not.toHaveTextContent(/more run/)
  })

  it('shows the per-kind scores, the rate only from 5 candidates, and switches the window', async () => {
    const k = (o: object) => ({ proposed: 6, candidates: 6, confirmed: 3, expired: 1, rate: 0.75, median_days_to_confirm: 4.5, ...o })
    const by_kind = {
      '30': { environment: k({}), decision: k({ candidates: 2, rate: null, median_days_to_confirm: null }) },
      '90': { environment: k({ confirmed: 9 }) },
    }
    renderPage(view([], { learning_stats: { ...STATS, by_kind } }))
    const t = await screen.findByTestId('kind-stats')
    expect(within(t).getByTestId('kind-stat-environment')).toHaveTextContent('75% confirmed')
    expect(within(t).getByTestId('kind-stat-environment')).toHaveTextContent('9 confirmed')
    expect(within(t).queryByTestId('kind-stat-decision')).toBeNull() // the 90-day window is shown first
    await userEvent.click(within(t).getByTestId('kind-window-30'))
    const d = within(t).getByTestId('kind-stat-decision')
    expect(within(d).getByTestId('kind-rate')).toHaveTextContent('n < 5')
    expect(d).toHaveTextContent('2 seen once')
  })

  it('expands a long candidate body with Show more', async () => {
    renderPage(view([], { learning_stats: STATS, candidates: [{ ...CAND, body_md: 'x'.repeat(200) }] }))
    const more = await screen.findByTestId('candidate-more')
    expect(screen.getByTestId('candidate-body').className).toContain('line-clamp-3')
    await userEvent.click(more)
    expect(screen.getByTestId('candidate-body').className).not.toContain('line-clamp-3')
    expect(more).toHaveTextContent('Show less')
  })

  it('shows no Seen once section without candidates', async () => {
    renderPage(view([], { learning_stats: STATS }))
    await screen.findByTestId('learning-stats')
    expect(screen.queryByTestId('seen-once')).toBeNull()
  })

  it('breaks the dropped learnings down by reason and says how many expire this week', async () => {
    renderPage(view([], { learning_stats: { ...STATS, dropped_by_reason: { file_missing: 2, command_not_in_trace: 1 }, expiring_this_week: 2 } }))
    expect(await screen.findByTestId('dropped-reasons')).toHaveTextContent('file not found (2), command not run (1)')
    expect(screen.getByTestId('expiring-week')).toHaveTextContent('2 seen once expire this week')
  })
})

describe('Knowledge page: the pending diff', () => {
  it('lists every pending note ticked, with its change and a diff', async () => {
    renderPage(view([UV, DEPLOY]))
    const card = await screen.findByTestId(`pending-${UV.id}`)
    expect(within(card).getByRole('checkbox', { name: 'Accept Run tests with uv' })).toBeChecked()
    expect(within(card).getByText('New')).toBeInTheDocument()
    expect(within(screen.getByTestId(`pending-${DEPLOY.id}`)).getByText('Changed')).toBeInTheDocument()
    expect(within(screen.getByTestId(`pending-${DEPLOY.id}`)).getByText('team')).toBeInTheDocument()
    expect(within(card).getByTestId('note-diff')).toHaveTextContent('+Use `uv run pytest`.')
    expect(screen.getByTestId('approve-summary')).toHaveTextContent('2 of 2 notes will be merged')
  })

  it('explains each note, with a fallback when none was recorded', async () => {
    const bare = pnote({ id: 'repos/acme/widgets/gotchas/bare', path: 'repos/acme/widgets/gotchas/bare.md', title: 'Bare', why: '', solves: '  ' })
    renderPage(view([UV, bare]))
    const card = await screen.findByTestId(`pending-${UV.id}`)
    expect(within(card).getByTestId('note-why')).toHaveTextContent('Why it was added')
    expect(within(card).getByTestId('note-why')).toHaveTextContent(UV.why)
    expect(within(card).getByTestId('note-solves')).toHaveTextContent('What it solves')
    expect(within(card).getByTestId('note-solves')).toHaveTextContent(UV.solves)
    const b = screen.getByTestId(`pending-${bare.id}`)
    expect(within(b).getByTestId('note-explain-missing')).toHaveTextContent('No explanation was recorded for this note.')
    expect(within(b).queryByTestId('note-why')).toBeNull()
  })

  it('approves with an unticked note and its picked reason', async () => {
    const user = userEvent.setup()
    m.approveBrain.mockResolvedValue(view([]))
    renderPage(view([UV, DEPLOY]))
    const deploy = await screen.findByTestId(`pending-${DEPLOY.id}`)
    expect(within(deploy).queryByTestId('reason-picker')).toBeNull()
    await user.click(within(deploy).getByRole('checkbox'))
    expect(screen.getByTestId('approve-summary')).toHaveTextContent('1 of 2 notes will be merged, 1 dropped')
    expect(screen.getByTestId('approve')).toHaveTextContent('Merge 1 note')
    // Merge waits for a reason
    expect(screen.getByTestId('approve')).toBeDisabled()
    expect(screen.getByTestId('approve-hint')).toHaveTextContent('Pick a reason for each unticked note')
    await user.click(within(deploy).getByTestId('reason-duplicate'))
    expect(within(deploy).getByTestId('reason-duplicate')).toHaveAttribute('aria-checked', 'true')
    await user.click(screen.getByTestId('approve'))
    await waitFor(() => expect(m.approveBrain).toHaveBeenCalledTimes(1))
    expect(m.approveBrain.mock.calls[0][1]).toEqual({ accepted: [UV.id], refusals: { [DEPLOY.id]: { code: 'duplicate', text: '' } } })
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Brain updated', expect.anything()))
  })

  it('"Other" asks for a line of text before Merge is enabled', async () => {
    const user = userEvent.setup()
    m.approveBrain.mockResolvedValue(view([]))
    renderPage(view([UV, DEPLOY]))
    const deploy = await screen.findByTestId(`pending-${DEPLOY.id}`)
    await user.click(within(deploy).getByRole('checkbox'))
    expect(within(deploy).queryByTestId('reason-text')).toBeNull()
    await user.click(within(deploy).getByTestId('reason-other'))
    expect(screen.getByTestId('approve')).toBeDisabled()
    await user.type(within(deploy).getByTestId('reason-text'), '  too vague ')
    await user.click(screen.getByTestId('approve'))
    await waitFor(() => expect(m.approveBrain).toHaveBeenCalledTimes(1))
    expect(m.approveBrain.mock.calls[0][1]).toEqual({ accepted: [UV.id], refusals: { [DEPLOY.id]: { code: 'other', text: 'too vague' } } })
  })

  it('disables Merge when every note is unticked and says why', async () => {
    const user = userEvent.setup()
    renderPage(view([UV]))
    await user.click(await screen.findByRole('checkbox'))
    expect(screen.getByTestId('approve')).toBeDisabled()
    expect(screen.getByTestId('approve-hint')).toHaveTextContent('Tick at least one note')
  })

  it('keeps a picked reason when a note is ticked again', async () => {
    const user = userEvent.setup()
    renderPage(view([UV, DEPLOY]))
    const box = within(await screen.findByTestId(`pending-${UV.id}`)).getByRole('checkbox')
    await user.click(box)
    await user.click(screen.getByTestId('reason-trivial'))
    await user.click(box)
    expect(screen.queryByTestId('reason-picker')).toBeNull()
    expect(screen.getByTestId('reason-kept')).toBeInTheDocument()
    await user.click(box)
    expect(screen.getByTestId('reason-trivial')).toHaveAttribute('aria-checked', 'true')
  })

  it('lists the notes that merged without approval and removes one with a reason', async () => {
    const user = userEvent.setup()
    const merged = { id: 'repos/acme/widgets/gotchas/howto', path: 'repos/acme/widgets/gotchas/howto.md', title: 'Run one test', kind: 'test-howto', merged_at: new Date().toISOString() }
    m.removeAutoMerged.mockResolvedValue(view([], { approval: 'decisions', auto_merged: [] }))
    renderPage(view([], { approval: 'decisions', auto_merged: [merged] }))
    const row = await screen.findByTestId(`merged-${merged.id}`)
    expect(screen.getByTestId('approval-mode')).toHaveTextContent('Only test how-to, environment and flaky-test notes with checked evidence merge by themselves.')
    expect(within(row).getByTestId('merged-kind')).toHaveTextContent('Test how-to')
    expect(row).toHaveTextContent('Run one test')
    await user.click(within(row).getByTestId('merged-remove'))
    expect(within(row).getByTestId('merged-confirm')).toBeDisabled()
    await user.click(within(row).getByTestId('reason-out_of_date'))
    await user.click(within(row).getByTestId('merged-confirm'))
    await waitFor(() => expect(m.removeAutoMerged).toHaveBeenCalledWith('widgets', merged.id, { code: 'out_of_date', text: '' }))
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Note removed', expect.anything()))
  })

  it('in Auto, lists what the judge dropped with its reason and lets one in anyway', async () => {
    const user = userEvent.setup()
    const dropped = { id: 'v-1a2b', path: 'repos/acme/widgets/gotchas/uv.md', title: 'Run uv sync first', kind: 'environment', code: 'duplicate' as const, reason: 'Same as the note on setup.', change: 'added' as const, dropped_at: new Date().toISOString() }
    m.letInDropped.mockResolvedValue(view([], { approval: 'auto', dropped: [] }))
    renderPage(view([], { approval: 'auto', dropped: [dropped] }))
    const row = await screen.findByTestId(`dropped-${dropped.id}`)
    expect(screen.getByTestId('approval-mode')).toHaveTextContent('A judge reads each new note against the code.')
    expect(screen.getByTestId('brain-dropped')).toHaveTextContent('Dropped by the judge')
    expect(within(row).getByTestId('dropped-code')).toHaveTextContent('Duplicate')
    expect(within(row).getByTestId('dropped-reason')).toHaveTextContent('The judge refused this note. Same as the note on setup.')
    await user.click(within(row).getByTestId('dropped-let-in'))
    await waitFor(() => expect(m.letInDropped).toHaveBeenCalledWith('widgets', dropped.id))
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Let in “Run uv sync first”', expect.anything()))
  })

  it('in Auto, shows the judge\'s sentence on a pending note it was unsure about', async () => {
    renderPage(view([{ ...UV, judge: { reason: 'A decision that is not an answer of yours.' } }], { approval: 'auto' }))
    const card = await screen.findByTestId(`pending-${UV.id}`)
    expect(within(card).getByTestId('judge-unsure')).toHaveTextContent('The judge is not sure: A decision that is not an answer of yours.')
  })

  it('shows no "Merged without approval" list when nothing merged by itself', async () => {
    renderPage(view([UV]))
    await screen.findByTestId(`pending-${UV.id}`)
    expect(screen.queryByTestId('brain-merged')).toBeNull()
    expect(screen.queryByTestId('brain-dropped')).toBeNull()
    expect(screen.queryByTestId('judge-unsure')).toBeNull()
    expect(screen.queryByTestId('approval-mode')).toBeNull()
  })

  it('asks before discarding everything, and Keep them cancels', async () => {
    const user = userEvent.setup()
    m.rejectBrain.mockResolvedValue(view([]))
    renderPage(view([UV, DEPLOY]))
    await user.click(await screen.findByTestId('discard-all'))
    expect(m.rejectBrain).not.toHaveBeenCalled()
    expect(screen.getByTestId('discard-confirm')).toHaveTextContent('Discard all 2 pending notes?')
    expect(screen.getByTestId('discard-confirm')).toHaveTextContent('Discarding saves no reason; untick notes to say why.')
    expect(screen.getByTestId('discard-cancel')).toHaveFocus()
    await user.click(screen.getByTestId('discard-cancel'))
    expect(screen.getByTestId('approve')).toBeInTheDocument()
    expect(m.rejectBrain).not.toHaveBeenCalled()
    await user.click(screen.getByTestId('discard-all'))
    await user.click(screen.getByTestId('discard-confirm-button'))
    await waitFor(() => expect(m.rejectBrain).toHaveBeenCalledTimes(1))
  })

  it('says so when someone else already handled the pending notes (409)', async () => {
    const user = userEvent.setup()
    m.approveBrain.mockRejectedValue(new HttpError(409, 'nothing is pending', 'nothing_pending'))
    renderPage(view([UV]))
    await user.click(await screen.findByTestId('approve'))
    await waitFor(() => expect(toast.info).toHaveBeenCalledWith('Nothing to approve', expect.anything()))
  })

  it('shows an empty state with the number of raw entries waiting', async () => {
    renderPage(view([], { raw_waiting: 2 }))
    expect(await screen.findByTestId('empty-pending')).toHaveTextContent('2 raw entries are waiting')
    expect(screen.getByTestId('empty-notes')).toBeInTheDocument()
  })

  it('starts the librarian from "Run librarian"', async () => {
    const user = userEvent.setup()
    m.updateBrain.mockResolvedValue({ started: true, reason: null })
    const v = view([])
    renderPage(v)
    const button = await screen.findByTestId('update-brain')
    expect(button).toHaveTextContent('Run librarian')
    await user.click(button)
    await waitFor(() => expect(m.updateBrain).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('The librarian is running', expect.anything()))
  })

  it('says why when the librarian has nothing to do', async () => {
    const user = userEvent.setup()
    const reason = 'Nothing new: the only lint problems are the ones the last run already tried to fix (1).'
    m.updateBrain.mockResolvedValue({ started: false, reason })
    renderPage(view([]))
    await user.click(await screen.findByTestId('update-brain'))
    await waitFor(() => expect(toast.info).toHaveBeenCalledWith('Nothing for the librarian to do', { description: reason }))
  })

  it('shows the updating banner while the librarian runs', async () => {
    const v = view([]); v.pending.updating = true
    renderPage(v)
    expect(await screen.findByTestId('brain-updating')).toBeInTheDocument()
    expect(screen.getByTestId('update-brain')).toBeDisabled()
  })

  it('shows a load error with a retry', async () => {
    m.getBrain.mockRejectedValue(new Error('boom'))
    renderApp(<KnowledgePage />, { path: '/r/widgets/knowledge', route: '/r/:repo/knowledge' })
    expect(await screen.findByTestId('knowledge-error')).toBeInTheDocument()
  })
})

describe('Knowledge page: the notes', () => {
  const notes = [
    bnote(),
    bnote({ id: 'repos/acme/widgets/gotchas/old', path: 'repos/acme/widgets/gotchas/old.md', title: 'Old thing', stale: true, summary: 'dusty', obsidian_url: null }),
    bnote({ id: 'repos/acme/widgets/conventions/ship', path: 'repos/acme/widgets/conventions/ship.md', title: 'Ship rules', team: true, type: 'convention', summary: 'ship it' }),
  ]

  it('lists notes with the stale marker, Obsidian links and a filter', async () => {
    const user = userEvent.setup()
    renderPage(view([], { notes }))
    const old = await screen.findByTestId('note-repos/acme/widgets/gotchas/old')
    expect(within(old).getByTestId('badge-stale')).toBeInTheDocument()
    expect(within(old).queryByTestId('open-obsidian')).toBeNull()
    expect(within(screen.getByTestId('note-repos/acme/widgets/gotchas/uv')).getByTestId('open-obsidian')).toHaveAttribute('href', expect.stringMatching(/^obsidian:\/\/open\?path=/))
    await user.type(screen.getByRole('searchbox', { name: 'Filter notes' }), 'ship')
    expect(screen.queryByText('Old thing')).toBeNull()
    expect(screen.getByText('Ship rules')).toBeInTheDocument()
    await user.clear(screen.getByRole('searchbox'))
    await user.type(screen.getByRole('searchbox'), 'nothing like it')
    expect(screen.getByText(/No note matches/)).toBeInTheDocument()
  })

  describe('use by agents', () => {
    const used = [
      bnote({ id: 'a', title: 'Alpha', shown: 5, opened: 0, delivered: 0, last_used: null }),
      bnote({ id: 'b', title: 'Bravo', shown: 2, opened: 4, delivered: 40, last_used: new Date(Date.now() - 3 * 3600_000).toISOString() }),
      bnote({ id: 'c', title: 'Charlie', shown: 9, opened: 1, delivered: 12, last_used: new Date(Date.now() - 2 * 86400_000).toISOString() }),
    ]
    const order = () => within(screen.getByRole('list', { name: 'Notes' })).getAllByRole('listitem').map((li) => li.getAttribute('data-testid'))

    it('shows Shown, Delivered and Last used for each note', async () => {
      renderPage(view([], { notes: used }))
      const b = await screen.findByTestId('note-b')
      expect(within(b).getByTestId('use-shown')).toHaveTextContent('2')
      expect(within(b).getByTestId('use-delivered')).toHaveTextContent('40')
      expect(within(b).getByTestId('use-last')).toHaveTextContent('3h ago')
      expect(within(screen.getByTestId('note-a')).getByTestId('use-last')).toHaveTextContent('never')
      // one block per row: on the phone it wraps under the title, from `sm` it is a column group
      expect(within(b).getByTestId('note-use').className).toMatch(/basis-full/)
    })

    it('sorts by Shown, Delivered and Last used, and flips the direction', async () => {
      const user = userEvent.setup()
      renderPage(view([], { notes: used }))
      await screen.findByTestId('note-a')
      expect(order()).toEqual(['note-a', 'note-b', 'note-c'])
      await user.selectOptions(screen.getByTestId('note-sort'), 'shown')
      expect(order()).toEqual(['note-c', 'note-a', 'note-b'])
      await user.selectOptions(screen.getByTestId('note-sort'), 'delivered')
      expect(order()).toEqual(['note-b', 'note-c', 'note-a'])
      await user.selectOptions(screen.getByTestId('note-sort'), 'last_used')
      expect(order()).toEqual(['note-b', 'note-c', 'note-a'])
      await user.click(screen.getByTestId('note-sort-dir'))
      expect(order()).toEqual(['note-a', 'note-c', 'note-b'])
    })

    it('filters to the notes never opened', async () => {
      const user = userEvent.setup()
      renderPage(view([], { notes: used }))
      await user.click(await screen.findByTestId('never-opened'))
      expect(order()).toEqual(['note-a'])
      expect(screen.getByTestId('never-opened')).toHaveAttribute('aria-pressed', 'true')
      await user.type(screen.getByRole('searchbox', { name: 'Filter notes' }), 'zzz')
      expect(screen.getByText(/No note matches/)).toBeInTheDocument()
    })
  })

  describe('kind', () => {
    const kinds = [
      bnote({ id: 'a', title: 'Alpha', kind: 'decision' }),
      bnote({ id: 'b', title: 'Bravo', kind: 'test-howto' }),
      bnote({ id: 'c', title: 'Charlie', kind: '' }),
    ]
    const order = () => within(screen.getByRole('list', { name: 'Notes' })).getAllByRole('listitem').map((li) => li.getAttribute('data-testid'))

    it('shows the kind of each note, and of a pending note', async () => {
      renderPage(view([pnote({ kind: 'convention' })], { notes: kinds }))
      expect(within(await screen.findByTestId('note-a')).getByTestId('note-kind')).toHaveTextContent('Decision')
      expect(within(screen.getByTestId('note-b')).getByTestId('note-kind')).toHaveTextContent('Test how-to')
      expect(within(screen.getByTestId('note-c')).queryByTestId('note-kind')).toBeNull()
      expect(screen.getByTestId('pending-kind')).toHaveTextContent('Convention')
    })

    it('filters by kind and "All kinds" brings the list back', async () => {
      const user = userEvent.setup()
      renderPage(view([], { notes: kinds }))
      const select = await screen.findByTestId('note-kind-filter')
      expect(select).toHaveAccessibleName('Filter by kind')
      expect(select.className).toMatch(/max-md:h-11/)
      expect(order()).toEqual(['note-a', 'note-b', 'note-c'])
      await user.selectOptions(select, 'test-howto')
      expect(order()).toEqual(['note-b'])
      await user.selectOptions(select, 'flaky-test')
      expect(screen.getByText('No note matches these filters.')).toBeInTheDocument()
      await user.selectOptions(select, '')
      expect(order()).toEqual(['note-a', 'note-b', 'note-c'])
    })
  })

  it('promotes team notes to CLAUDE.md through one pull request', async () => {
    const user = userEvent.setup()
    m.openClaudeMdPr.mockResolvedValue({ pr: { number: 7, url: 'u' }, items: ['Ship rules'] })
    renderPage(view([], { notes }))
    await user.click(await screen.findByTestId('promote-team'))
    await waitFor(() => expect(m.openClaudeMdPr).toHaveBeenCalledTimes(1))
    expect(toast.success).toHaveBeenCalledWith('Pull request opened', expect.anything())
  })

  it('says so when no team note is missing from CLAUDE.md (409)', async () => {
    const user = userEvent.setup()
    m.openClaudeMdPr.mockRejectedValue(new HttpError(409, 'No team notes that CLAUDE.md does not have yet', { reason: 'nothing_approved' }))
    renderPage(view([], { notes }))
    await user.click(await screen.findByTestId('promote-team'))
    await waitFor(() => expect(toast.info).toHaveBeenCalledWith('Nothing new for CLAUDE.md', { description: 'CLAUDE.md already has every team note' }))
    expect(toast.success).not.toHaveBeenCalled()
  })

  it('lists lint problems', async () => {
    renderPage(view([], { notes, lint: ['[[x]] is not in index.md'] }))
    expect(await screen.findByTestId('brain-lint')).toHaveTextContent('1 problem found by lint')
  })
})

describe('Knowledge page: re-check and retired notes (docs/brain.md §13)', () => {
  const retired = {
    id: 'repos/acme/widgets/retired/old', path: 'repos/acme/widgets/retired/old.md', title: 'An old how-to', kind: 'test-howto',
    retired: '2026-12-01', reason: 'No step opened it in 30 days.', restore_to: 'repos/acme/widgets/gotchas/old.md',
  }

  it('says when a note was confirmed, or that its re-check is pending', async () => {
    renderPage(view([], { notes: [
      bnote({ id: 'a', title: 'Alpha', last_confirmed: '2026-12-01', confirmed_commit: 'abc1234' }),
      bnote({ id: 'b', title: 'Bravo', recheck_pending: true, last_confirmed: '2026-11-01' }),
      bnote({ id: 'c', title: 'Charlie' }),
    ] }))
    expect(within(await screen.findByTestId('note-a')).getByTestId('note-recheck')).toHaveTextContent('Confirmed on 2026-12-01')
    expect(within(screen.getByTestId('note-b')).getByTestId('note-recheck')).toHaveTextContent('Re-check pending')
    expect(within(screen.getByTestId('note-c')).queryByTestId('note-recheck')).toBeNull()
  })

  it('lists the retired notes under the Retired filter, and Restore brings one back', async () => {
    const user = userEvent.setup()
    m.getRetiredNotes.mockResolvedValue([retired])
    m.restoreNote.mockResolvedValue([])
    renderPage(view([], { notes: [bnote({ id: 'a', title: 'Alpha' })] }))
    await user.click(await screen.findByTestId('show-retired'))
    const row = await screen.findByTestId(`retired-${retired.id}`)
    expect(row).toHaveTextContent('An old how-to')
    expect(row).toHaveTextContent('Retired')
    expect(within(row).getByTestId('retired-meta').querySelector('time')).toHaveAttribute('datetime', '2026-12-01')
    expect(within(row).getByTestId('retired-reason')).toHaveAttribute('title', 'No step opened it in 30 days.')
    expect(within(row).getByTestId('retired-reason').className).toMatch(/line-clamp-2/)
    expect(screen.getByRole('heading', { name: /Retired notes/ })).toHaveTextContent('(1)')
    for (const id of ['note-sort', 'note-kind-filter', 'never-opened']) expect(screen.getByTestId(id)).toBeDisabled()
    expect(screen.getByRole('searchbox', { name: 'Filter notes' })).toBeDisabled()
    expect(within(row).getByRole('button', { name: 'Restore An old how-to' })).toBeInTheDocument()
    expect(screen.queryByTestId('note-a')).toBeNull()
    await user.click(within(row).getByTestId('restore-note'))
    await waitFor(() => expect(m.restoreNote).toHaveBeenCalledWith('widgets', retired.id))
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Note restored', { description: 'Back in repos/acme/widgets/gotchas and in the index.' }))
  })

  it('says so when nothing is retired, and goes back to the notes', async () => {
    const user = userEvent.setup()
    m.getRetiredNotes.mockResolvedValue([])
    renderPage(view([], { notes: [bnote({ id: 'a', title: 'Alpha' })] }))
    await user.click(await screen.findByTestId('show-retired'))
    expect(await screen.findByTestId('empty-retired')).toBeInTheDocument()
    await user.click(screen.getByTestId('show-retired'))
    expect(await screen.findByTestId('note-a')).toBeInTheDocument()
  })

  it('explains a restore that fails because the old name is taken', async () => {
    const user = userEvent.setup()
    m.getRetiredNotes.mockResolvedValue([retired])
    m.restoreNote.mockRejectedValue(new HttpError(409, 'cannot restore', null))
    renderPage(view([], { notes: [] }))
    await user.click(await screen.findByTestId('show-retired'))
    await user.click(await screen.findByTestId('restore-note'))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Could not restore the note', { description: 'A note already has its old name.' }))
  })
})

describe('Knowledge page: notes list details (#769)', () => {
  const order = () => within(screen.getByRole('list', { name: 'Notes' })).getAllByRole('listitem').map((li) => li.getAttribute('data-testid'))

  it('shows an empty-counter line when every learning counter is zero, and still lists the pending note without Explain rows', async () => {
    const onlyProvenance = pnote({ why: '', solves: '', trigger: 'failure', runs: 1 })
    renderPage(view([onlyProvenance], { learning_stats: { proposed: 0, dropped: 0, candidates: 0, expired: 0, notes: 0 } }))
    expect(await screen.findByTestId('learning-stats')).toHaveTextContent('No learnings proposed yet in the last 30 days.')
    const card = screen.getByTestId(`pending-${onlyProvenance.id}`)
    expect(within(card).queryByTestId('note-why')).toBeNull()
    expect(within(card).queryByTestId('note-solves')).toBeNull()
    expect(within(card).getByTestId('note-trigger')).toBeInTheDocument()
  })

  it('hints that counters start with usage tracking only while every counter is zero', async () => {
    const { unmount } = renderPage(view([], { notes: [bnote({ id: 'a', title: 'Alpha' })] }))
    expect(await screen.findByTestId('usage-hint')).toHaveTextContent('Counted from runs since usage tracking began')
    unmount()
    renderPage(view([], { notes: [bnote({ id: 'a', title: 'Alpha', shown: 3 })] }))
    await screen.findByTestId('note-a')
    expect(screen.queryByTestId('usage-hint')).toBeNull()
  })

  it('marks a note without a kind, filters "Not classified" and labels the use columns once from sm up', async () => {
    const user = userEvent.setup()
    renderPage(view([], { notes: [bnote({ id: 'a', title: 'Alpha', kind: 'decision' }), bnote({ id: 'b', title: 'Bravo', kind: '' })] }))
    expect(within(await screen.findByTestId('note-b')).getByTestId('note-no-kind')).toHaveTextContent('No kind')
    expect(within(screen.getByTestId('note-a')).queryByTestId('note-no-kind')).toBeNull()
    expect(screen.getByTestId('note-use-header')).toHaveTextContent('ShownDeliveredLast used')
    expect(within(screen.getByTestId('note-a')).getByText('Shown').className).toMatch(/sm:sr-only/)
    await user.selectOptions(screen.getByTestId('note-kind-filter'), 'Not classified')
    expect(order()).toEqual(['note-b'])
  })

  it('names the Retired toggle state and keeps the notes heading count', async () => {
    renderPage(view([], { notes: [bnote({ id: 'a', title: 'Alpha' })] }))
    expect(await screen.findByRole('heading', { name: /^Notes/ })).toHaveTextContent('(1)')
  })

  it('puts the Keep and Drop buttons at the 44px size below md', async () => {
    renderPage(view([], { learning_stats: STATS, candidates: [{ id: 'c-1', title: 'T', body_md: '', kind: '', first_seen: '2026-12-01T00:00:00Z', expires_at: new Date(Date.now() + 10 * 86_400_000).toISOString() }] }))
    expect((await screen.findByTestId('candidate-keep')).className).toMatch(/max-md:h-11/)
    expect(screen.getByTestId('candidate-drop').className).toMatch(/max-md:h-11/)
  })
})

describe('Knowledge page: focus, reasons and promote (#769)', () => {
  const merged = (n: string) => ({ id: `repos/acme/widgets/gotchas/${n}`, path: `repos/acme/widgets/gotchas/${n}.md`, title: `Note ${n}`, kind: 'test-howto', merged_at: new Date().toISOString() })

  it('moves focus to the first reason chip when Remove opens the picker, and back to Remove on Keep it', async () => {
    const user = userEvent.setup()
    const a = merged('a')
    renderPage(view([], { approval: 'decisions', auto_merged: [a] }))
    const row = await screen.findByTestId(`merged-${a.id}`)
    await user.click(within(row).getByTestId('merged-remove'))
    expect(within(row).getByTestId('reason-wrong')).toHaveFocus()
    await user.click(within(row).getByTestId('merged-cancel'))
    expect(within(row).getByTestId('merged-remove')).toHaveFocus()
  })

  it('moves focus to the heading after a Remove, or to the Notes heading when the list is empty', async () => {
    const user = userEvent.setup()
    const a = merged('a'), b = merged('b')
    m.removeAutoMerged.mockResolvedValueOnce(view([], { auto_merged: [b] })).mockResolvedValueOnce(view([], { auto_merged: [] }))
    renderPage(view([], { approval: 'decisions', auto_merged: [a, b] }))
    const rowA = await screen.findByTestId(`merged-${a.id}`)
    await user.click(within(rowA).getByTestId('merged-remove'))
    await user.click(within(rowA).getByTestId('reason-wrong'))
    m.getBrain.mockResolvedValue(view([], { auto_merged: [b] }))
    await user.click(within(rowA).getByTestId('merged-confirm'))
    await waitFor(() => expect(screen.getByRole('heading', { name: /Merged without approval/ })).toHaveFocus())
    await waitFor(() => expect(screen.queryByTestId(`merged-${a.id}`)).toBeNull())
    const rowB = screen.getByTestId(`merged-${b.id}`)
    await user.click(within(rowB).getByTestId('merged-remove'))
    await user.click(within(rowB).getByTestId('reason-wrong'))
    m.getBrain.mockResolvedValue(view([], { auto_merged: [] }))
    await user.click(within(rowB).getByTestId('merged-confirm'))
    await waitFor(() => expect(document.getElementById('notes-title')).toHaveFocus())
  })

  it('makes the reason chips one tab stop and moves with the arrow keys', async () => {
    const user = userEvent.setup()
    renderPage(view([UV]))
    await user.click(await screen.findByTestId('note-check'))
    const chips = within(screen.getByTestId('reason-picker')).getAllByRole('radio')
    expect(chips.map((c) => c.tabIndex)).toEqual([0, -1, -1, -1, -1])
    chips[0].focus()
    await user.keyboard('{ArrowRight}')
    expect(screen.getByTestId('reason-trivial')).toHaveFocus()
    expect(screen.getByTestId('reason-trivial')).toHaveAttribute('aria-checked', 'true')
    expect(chips.map((c) => c.tabIndex)).toEqual([-1, 0, -1, -1, -1])
    await user.keyboard('{ArrowLeft}{ArrowLeft}')
    expect(screen.getByTestId('reason-other')).toHaveFocus()
  })

  it('names the pull request on the Promote button', async () => {
    renderPage(view([], { notes: [bnote({ team: true })] }))
    expect(await screen.findByTestId('promote-team')).toHaveTextContent('Open CLAUDE.md PR (1 team note)')
  })

  it.each(['github_not_configured', 'pr_already_open'])('shows a %s 409 as an error, not as "nothing new"', async (reason) => {
    const user = userEvent.setup()
    m.openClaudeMdPr.mockRejectedValue(new HttpError(409, 'blocked', { reason }))
    renderPage(view([], { notes: [bnote({ team: true })] }))
    await user.click(await screen.findByTestId('promote-team'))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Could not open the pull request', { description: 'blocked' }))
    expect(toast.info).not.toHaveBeenCalled()
  })
})

describe('Knowledge page: the Map tab (#870)', () => {
  it('opens the map next to the notes and goes back', async () => {
    m.getBrainMap.mockReturnValue(new Promise(() => undefined))
    renderPage(view([]))
    expect(await screen.findByTestId('knowledge-brain')).toBeInTheDocument()
    expect(m.getBrainMap).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('radio', { name: 'Map' }))
    expect(await screen.findByTestId('knowledge-map')).toBeInTheDocument()
    expect(screen.queryByTestId('knowledge-brain')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('radio', { name: 'Notes' }))
    expect(await screen.findByTestId('knowledge-brain')).toBeInTheDocument()
  })
})
