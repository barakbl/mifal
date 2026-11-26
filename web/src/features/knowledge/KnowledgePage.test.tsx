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
      listRepos: vi.fn(), getBrain: vi.fn(), approveBrain: vi.fn(), rejectBrain: vi.fn(), updateBrain: vi.fn(), promoteBrain: vi.fn(),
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
    expect(within(b).getByTestId('note-why')).toHaveTextContent('No explanation was recorded for this note.')
    expect(within(b).getByTestId('note-solves')).toHaveTextContent('No explanation was recorded for this note.')
  })

  it('approves with an unticked note and its reason', async () => {
    const user = userEvent.setup()
    m.approveBrain.mockResolvedValue(view([]))
    renderPage(view([UV, DEPLOY]))
    const deploy = await screen.findByTestId(`pending-${DEPLOY.id}`)
    expect(within(deploy).queryByTestId('note-reason')).toBeNull()
    await user.click(within(deploy).getByRole('checkbox'))
    expect(screen.getByTestId('approve-summary')).toHaveTextContent('1 of 2 notes will be merged, 1 dropped')
    expect(within(deploy).getByTestId('note-reason')).toHaveFocus()  // unticking moves focus to the reason
    expect(screen.getByTestId('approve')).toHaveTextContent('Merge 1 note')
    await user.type(within(deploy).getByTestId('note-reason'), '  too vague ')
    await user.click(screen.getByTestId('approve'))
    await waitFor(() => expect(m.approveBrain).toHaveBeenCalledTimes(1))
    expect(m.approveBrain.mock.calls[0][1]).toEqual({ accepted: [UV.id], reasons: { [DEPLOY.id]: 'too vague' } })
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Brain updated', expect.anything()))
  })

  it('disables Merge when every note is unticked and says why', async () => {
    const user = userEvent.setup()
    renderPage(view([UV]))
    await user.click(await screen.findByRole('checkbox'))
    expect(screen.getByTestId('approve')).toBeDisabled()
    expect(screen.getByTestId('approve-hint')).toHaveTextContent('Tick at least one note')
  })

  it('keeps a typed reason when a note is ticked again', async () => {
    const user = userEvent.setup()
    renderPage(view([UV]))
    const box = await screen.findByRole('checkbox')
    await user.click(box)
    await user.type(screen.getByTestId('note-reason'), 'meh')
    await user.click(box)
    expect(screen.queryByTestId('note-reason')).toBeNull()
    expect(screen.getByTestId('reason-kept')).toBeInTheDocument()
    await user.click(box)
    expect(screen.getByTestId('note-reason')).toHaveValue('meh')
  })

  it('asks before discarding everything, and Keep them cancels', async () => {
    const user = userEvent.setup()
    m.rejectBrain.mockResolvedValue(view([]))
    renderPage(view([UV, DEPLOY]))
    await user.click(await screen.findByTestId('discard-all'))
    expect(m.rejectBrain).not.toHaveBeenCalled()
    expect(screen.getByTestId('discard-confirm')).toHaveTextContent('Discard all 2 pending notes?')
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
    bnote({ id: 'repos/acme/widgets/gotchas/old', path: 'repos/acme/widgets/gotchas/old.md', title: 'Old thing', stale: true, orphan: true, summary: 'dusty', obsidian_url: null }),
    bnote({ id: 'repos/acme/widgets/conventions/ship', path: 'repos/acme/widgets/conventions/ship.md', title: 'Ship rules', team: true, type: 'convention', summary: 'ship it' }),
  ]

  it('lists notes with stale and orphan markers, Obsidian links and a filter', async () => {
    const user = userEvent.setup()
    renderPage(view([], { notes }))
    const old = await screen.findByTestId('note-repos/acme/widgets/gotchas/old')
    expect(within(old).getByTestId('badge-stale')).toBeInTheDocument()
    expect(within(old).getByTestId('badge-orphan')).toBeInTheDocument()
    expect(within(old).queryByTestId('open-obsidian')).toBeNull()
    expect(within(screen.getByTestId('note-repos/acme/widgets/gotchas/uv')).getByTestId('open-obsidian')).toHaveAttribute('href', expect.stringMatching(/^obsidian:\/\/open\?path=/))
    await user.type(screen.getByRole('searchbox', { name: 'Filter notes' }), 'ship')
    expect(screen.queryByText('Old thing')).toBeNull()
    expect(screen.getByText('Ship rules')).toBeInTheDocument()
    await user.clear(screen.getByRole('searchbox'))
    await user.type(screen.getByRole('searchbox'), 'nothing like it')
    expect(screen.getByText(/No note matches/)).toBeInTheDocument()
  })

  it('promotes team notes to CLAUDE.md through one pull request', async () => {
    const user = userEvent.setup()
    m.promoteBrain.mockResolvedValue([{ id: 'k1' }])
    m.openClaudeMdPr.mockResolvedValue({ pr: { number: 7, url: 'u' }, items: ['k1'] })
    renderPage(view([], { notes }))
    await user.click(await screen.findByTestId('promote-team'))
    await waitFor(() => expect(m.openClaudeMdPr).toHaveBeenCalledTimes(1))
    expect(toast.success).toHaveBeenCalledWith('Pull request opened', expect.anything())
  })

  it('lists lint problems', async () => {
    renderPage(view([], { notes, lint: ['[[x]] is not in index.md'] }))
    expect(await screen.findByTestId('brain-lint')).toHaveTextContent('1 problem found by lint')
  })
})
