import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { InspectorNote, InspectorSuggestion, InspectorView, RunRecord } from '@/lib/api/types'
import { InspectorPanel } from './InspectorPanel'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getInspector: vi.fn(), undoManagerEvent: vi.fn(), sendInspectorNote: vi.fn(), applyManagerOption: vi.fn(), dismissManagerProblem: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const note = (over: Partial<InspectorNote> = {}): InspectorNote => ({
  id: 'n1', at: '2026-01-01T00:00:00Z', sibling: 7, source: 5, cause: 'src/shared.py changed', text: '**What changed** (in #5): the helper', why: 'The handoff names it',
  evidence: { files: ['src/shared.py'], contract: '', plan_ref: '' }, comment_id: 1, delivered: 'run 1', state: 'delivered', event_id: 11, ...over,
})
const view = (over: Partial<InspectorView> = {}): InspectorView => ({
  run: 1, parked: true, pending_events: 0, map_md: '# Map\n\n- #5 a\n- #7 b', journal_md: '## Wake-up 1\n\nLooked.', notes: [note()], suggestions: [],
  skipped: [{ at: '2026-01-01T00:00:00Z', what: 'note to #9: other', why: 'the evidence does not name a file of the sibling' }], actions: [{ id: 11, at: '', text: '', ticket: 7, kind: 'action' }], ...over,
})
const suggestion = (over: Partial<InspectorSuggestion> = {}): InspectorSuggestion => ({
  key: 'inspector:3:pause:7:abc', kind: 'pause', sibling: 7, source: 5, cause: 'shared helper changed',
  reason: '#5 changed src/shared.py, which #7 builds on', evidence: ['src/shared.py'], state: 'waiting', at: '2026-01-01T00:00:00Z',
  result: '', event_id: null, undone: false, ...over,
})
const record = { ticket: '3', seq: 1, kind: 'umbrella', status: 'waiting', workflow_id: 'default' } as unknown as RunRecord

function setup(r: RunRecord = record, autonomous = false) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/r/widgets/runs/3/1']}>
        <Routes><Route path="/r/:repo/runs/:ticket/:seq" element={<InspectorPanel record={r} autonomous={autonomous} />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('InspectorPanel', () => {
  beforeEach(() => { vi.clearAllMocks(); m.getInspector.mockResolvedValue(view()) })

  it('an autonomous umbrella asks nobody: a closed, read-only note with no Approve, Dismiss, Send note or Check again (#1535)', async () => {
    m.getInspector.mockResolvedValue(view({
      suggestions: [suggestion()], notes: [note({ state: 'pending', event_id: null })], mode: 'integrated', phase: 'stuck', branch: 'mifal/umbrella-3',
    }))
    setup(record, true)
    const folded = await screen.findByTestId('inspector-folded')
    expect(folded.tagName).toBe('DETAILS')
    expect(folded).not.toHaveAttribute('open')
    await screen.findByTestId('inspector-suggestion')
    for (const id of ['inspector-approve', 'inspector-dismiss', 'inspector-send', 'inspector-retry', 'inspector-undo']) expect(screen.queryByTestId(id)).toBeNull()
  })

  it('shows the map, the notes, what it chose not to act on and the journal', async () => {
    setup()
    expect(await screen.findByTestId('inspector-map')).toHaveTextContent('#7 b')
    expect(screen.getByTestId('inspector-state')).toHaveTextContent('Parked')
    expect(screen.getByTestId('inspector-note')).toHaveTextContent('To #7')
    expect(screen.getByTestId('inspector-note')).toHaveTextContent('src/shared.py')
    expect(screen.getByTestId('inspector-skipped')).toHaveTextContent('does not name a file')
    expect(screen.getByTestId('inspector-journal')).toHaveTextContent('Wake-up 1')
  })

  it('undoes a sent note through the manager action', async () => {
    m.undoManagerEvent.mockResolvedValue({ ok: true, message: 'Hid the note to #7.' })
    setup()
    await userEvent.click(await screen.findByTestId('inspector-undo'))
    await waitFor(() => expect(m.undoManagerEvent).toHaveBeenCalledWith(expect.anything(), 11))
  })

  it('offers a suggested note to send and no Undo before it is sent', async () => {
    m.getInspector.mockResolvedValue(view({ notes: [note({ state: 'pending', event_id: null })] }))
    m.sendInspectorNote.mockResolvedValue({ ok: true, message: 'Sent' })
    setup()
    await userEvent.click(await screen.findByTestId('inspector-send'))
    expect(screen.queryByTestId('inspector-undo')).toBeNull()
    await waitFor(() => expect(m.sendInspectorNote).toHaveBeenCalledWith(expect.anything(), 3, 'n1'))
  })

  it('marks an undone note and shows nothing for another kind of run', async () => {
    m.getInspector.mockResolvedValue(view({ notes: [note({ state: 'hidden' })] }))
    setup()
    expect(await screen.findByTestId('inspector-note')).toHaveTextContent('Undone')
    expect(screen.queryByTestId('inspector-undo')).toBeNull()
  })

  it('renders nothing for a run that is not an umbrella run', () => {
    setup({ ...record, kind: 'issue' } as RunRecord)
    expect(screen.queryByTestId('inspector')).toBeNull()
    expect(m.getInspector).not.toHaveBeenCalled()
  })

  describe('suggestions (#829)', () => {
    it('shows the reason, the evidence and the affected ticket, and Approve runs the first option', async () => {
      m.getInspector.mockResolvedValue(view({ suggestions: [suggestion()] }))
      m.applyManagerOption.mockResolvedValue({ ok: true, message: 'Paused #7' })
      setup()
      const card = await screen.findByTestId('inspector-suggestion')
      expect(card).toHaveTextContent('Pause: #7')
      expect(card).toHaveTextContent('Needs your decision')
      expect(screen.getByTestId('inspector-suggestion-reason')).toHaveTextContent('which #7 builds on')
      expect(screen.getByTestId('inspector-suggestion-evidence')).toHaveTextContent('src/shared.py')
      await userEvent.click(screen.getByTestId('inspector-approve'))
      await waitFor(() => expect(m.applyManagerOption).toHaveBeenCalledWith(expect.anything(), 'inspector:3:pause:7:abc', 0))
    })

    it('a run-as-one suggestion shows the CI warning while it waits (#954)', async () => {
      const ci_warning = "CI won't run on PRs into mifal/umbrella-3: add it to the pull_request branches of ci.yml"
      m.getInspector.mockResolvedValue(view({ suggestions: [suggestion({ kind: 'run_as_one', ci_warning })] }))
      setup()
      expect(await screen.findByTestId('inspector-suggestion-ci-warning')).toHaveTextContent(ci_warning)
    })

    it('shows no CI warning when there is none', async () => {
      m.getInspector.mockResolvedValue(view({ suggestions: [suggestion({ kind: 'run_as_one' })] }))
      setup()
      await screen.findByTestId('inspector-suggestion')
      expect(screen.queryByTestId('inspector-suggestion-ci-warning')).toBeNull()
    })

    it('Dismiss calls the dismiss route; a re-plan says so', async () => {
      m.getInspector.mockResolvedValue(view({ suggestions: [suggestion({ kind: 'replan' })] }))
      m.dismissManagerProblem.mockResolvedValue({ ok: true, message: 'Dismissed' })
      setup()
      expect(await screen.findByTestId('inspector-suggestion')).toHaveTextContent('Send back for a new plan: #7')
      await userEvent.click(screen.getByTestId('inspector-dismiss'))
      await waitFor(() => expect(m.dismissManagerProblem).toHaveBeenCalledWith(expect.anything(), 'inspector:3:pause:7:abc'))
    })

    it('an approved suggestion has Undo and no Approve; a dismissed one only says so', async () => {
      m.getInspector.mockResolvedValue(view({ suggestions: [suggestion({ state: 'approved', event_id: 21, result: 'Paused #7' }), suggestion({ key: 'k2', state: 'dismissed' })] }))
      m.undoManagerEvent.mockResolvedValue({ ok: true, message: 'Lifted' })
      setup()
      const cards = await screen.findAllByTestId('inspector-suggestion')
      expect(cards[0]).toHaveTextContent('Approved')
      expect(cards[1]).toHaveTextContent('Dismissed')
      expect(screen.queryByTestId('inspector-approve')).toBeNull()
      await userEvent.click(screen.getByTestId('inspector-suggestion-undo'))
      await waitFor(() => expect(m.undoManagerEvent).toHaveBeenCalledWith(expect.anything(), 21))
    })
  })
})
