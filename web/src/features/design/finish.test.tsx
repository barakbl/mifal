import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api, HttpError } from '@/lib/api/client'
import type {
  BriefState, DesignOptionState, FinishGate, FinishResult, Flow, OptionsPlan, Requirement, ReviewState, SplitBlocker, SplitCheck, SplitDraft, SplitProposal, StudioState,
} from '@/lib/api/types'
import DesignStudioPage from './DesignStudioPage'
import { buildFinishRequest, buildingOrder, freeKey, moved, pairFlows, requirementProblems, swapPair, wouldCycle } from './FinishDialog'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getDesign: vi.fn(), getBrief: vi.fn(), getDesignOption: vi.fn(), listPins: vi.fn(), getDesignChat: vi.fn(), listRepos: vi.fn(),
      getDesignShots: vi.fn(), getDesignReview: vi.fn(), getFinishGate: vi.fn(), saveAnswers: vi.fn(), getOptionsPlan: vi.fn(), proposeDesignSplit: vi.fn(), getDesignSplit: vi.fn(), finishDesign: vi.fn(), addSpecReview: vi.fn(), checkDesignRestated: vi.fn(), checkDesignSplit: vi.fn(), takeDesignShots: vi.fn(), decideFinding: vi.fn(),
    },
  }
})
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))
vi.mock('@/components/site-header', () => ({ SiteHeader: () => <header /> }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const draft = (key: string, over: Partial<SplitDraft> = {}): SplitDraft => ({
  key, title: `Ticket ${key}`, body: `Body ${key}`, blocked_by: [], screens: [], workflow: 'default', start: false, flows: [], requirements: [], ...over,
})
const proposal = (over: Partial<SplitProposal> = {}): SplitProposal => ({
  tickets: [draft('t1'), draft('t2', { blocked_by: ['t1'] })], umbrella_title: 'Design: Settings', design_path: 'docs/design/9-settings/',
  has_ui: true, files: ['brief.md', 'demo/index.html'], fallback: false, paused: false, workflows: ['default', 'other'],
  default_workflow: 'default', flows: [], flows_note: '', requirements: [], ...over,
})
const check = (over: Partial<SplitCheck> = {}): SplitCheck => ({ stale: false, blockers: [], restated: [], ...over })
const blocker = (over: Partial<SplitBlocker>): SplitBlocker => ({ kind: 'owner', message: '', ticket: '', requirement: '', flow: '', screen: '', criterion: '', suggest: '', ...over })
const flow = (id: string, from: string, label: string, to: string, over: Partial<Flow> = {}): Flow => ({
  id, from: { screen: from, state: '', element: { selector: `#${id}`, label } }, to: { screen: to, state: '' }, kind: 'navigate',
  ambiguous: false, note: '', ...over,
})
const studio = (): StudioState => ({
  ticket: '9', seq: 1, status: 'waiting', stage: 'Design studio', budget_usd: 10, spent_usd: 1, remaining_usd: 9, paused: false,
  jobs: [], options: [{ id: 'a', versions: ['v1'] }],
})
const brief = (over: Partial<BriefState> = {}): BriefState => ({ markdown: '# T\n', has_ui: true, approved: true, comment_url: null, demos_exist: true, ...over })
const gate = (over: Partial<FinishGate> = {}): FinishGate => ({ can_finish: true, review_version: 'v1', blockers: [], ...over })
const plan = (picked: string | null): OptionsPlan => ({ rounds: [], current: 1, picked, brief_changed: false, build_cap_usd: 5 })
const result = (over: Partial<FinishResult> = {}): FinishResult => ({
  pr: { number: 30, url: 'https://x/pull/30' }, umbrella: { number: 33, url: 'https://x/33' }, notes_written: 2, closed: true, errors: [],
  umbrella_error: null, items: [
    { key: 't1', number: 31, url: 'https://x/31', started: false, error: null, warning: null },
    { key: 't2', number: 32, url: 'https://x/32', started: false, error: null, warning: null },
  ], ...over,
})

/** The Create button once the server's check of the list has answered (it is asked a moment after the last edit). */
async function createReady() {
  const b = screen.getByTestId('finish-create')
  await waitFor(() => expect(b).toBeEnabled())
  return b
}

function renderPage(path = '/r/test/design/9') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/r/:repo/design/:issue" element={<DesignStudioPage />} />
          <Route path="/r/:repo" element={<p>board</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return client
}

beforeEach(() => {
  vi.resetAllMocks()
  m.getDesign.mockResolvedValue(studio())
  m.getDesignOption.mockResolvedValue({ id: 'a', versions: [], building: null, failed: null, brief_changed: false, pending_messages: 0 } satisfies DesignOptionState)
  m.getBrief.mockResolvedValue(brief())
  m.listPins.mockResolvedValue([])
  m.getDesignChat.mockResolvedValue({ messages: [], paused: false })
  m.getDesignShots.mockResolvedValue({ status: 'none', error: '', shots: [], made_at: '' })
  m.getDesignReview.mockResolvedValue({ review: null, findings: [], gate: gate(), shots: { status: 'none', error: '', shots: [], made_at: '' } } satisfies ReviewState)
  m.getFinishGate.mockResolvedValue(gate())
  m.getOptionsPlan.mockResolvedValue(plan('a'))
  m.proposeDesignSplit.mockResolvedValue(proposal())
  m.getDesignSplit.mockRejectedValue(new HttpError(404, 'no saved split for this version'))
  m.finishDesign.mockResolvedValue(result())
  m.checkDesignSplit.mockResolvedValue(check())
})

describe('split helpers', () => {
  it('knows which blocked-by link would close a loop', () => {
    const all = [draft('a'), draft('b', { blocked_by: ['a'] }), draft('c', { blocked_by: ['b'] })]
    expect(wouldCycle(all, 'a', 'c')).toBe(true) // c waits for b waits for a
    expect(wouldCycle(all, 'a', 'a')).toBe(true)
    expect(wouldCycle(all, 'c', 'a')).toBe(false)
  })
  it('moves a ticket and stays put at the ends', () => {
    expect(moved(['a', 'b', 'c'], 2, -1)).toEqual(['a', 'c', 'b'])
    expect(moved(['a', 'b'], 0, -1)).toEqual(['a', 'b'])
  })
  it('picks the first unused key', () => {
    expect(freeKey([draft('t1'), draft('t3')])).toBe('t4')
  })

  it('names the umbrella only for several tickets', () => {
    expect(buildFinishRequest('a', [draft('t1')], true, 'U').umbrella_title).toBeNull()
    const req = buildFinishRequest('a', [draft('t1'), draft('t2')], false, ' U ')
    expect(req.umbrella_title).toBe('U')
    expect(req.docs_pr).toBe(false)
    expect(req.tickets[0]).toEqual({ key: 't1', title: 'Ticket t1', body: 'Body t1', blocked_by: [], workflow: 'default', start: false, flows: [], requirements: [], backend: false })
    expect(buildFinishRequest('a', [draft('t1', { backend: true })], true, '').tickets[0].backend).toBe(true)
  })
})

describe('the finish dialog', () => {
  it('proposes tickets, lets the person edit them and creates them', async () => {
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    const title = await screen.findByTestId('split-title-t1')
    expect(m.proposeDesignSplit).toHaveBeenCalledWith('test', 9, 'a')
    expect(screen.getByTestId('split-block-t2-t1')).toBeChecked()
    expect(screen.getByTestId('split-block-t1-t2')).toBeDisabled() // it would close a loop
    await user.clear(title)
    await user.type(title, 'Settings page')
    await user.click(screen.getByTestId('split-start-t1'))
    await user.click(await createReady())
    await waitFor(() => expect(m.finishDesign).toHaveBeenCalled())
    const body = m.finishDesign.mock.calls[0][2]
    expect(body.docs_pr).toBe(true)
    expect(body.umbrella_title).toBe('Design: Settings')
    expect(body.tickets.map((t: { title: string; start: boolean }) => [t.title, t.start])).toEqual([['Settings page', true], ['Ticket t2', false]])
    expect(await screen.findByTestId('finish-result')).toHaveTextContent('Docs PR #30')
    expect(screen.getByTestId('finish-result')).toHaveTextContent('Ticket #32')
    await user.click(screen.getByTestId('finish-done'))
    expect(await screen.findByText('board')).toBeInTheDocument()
  })

  it('opens the saved proposal without running the agent, shows its warnings, and "Propose again" runs it (#1150)', async () => {
    const user = userEvent.setup()
    m.getDesignSplit.mockResolvedValue(proposal({ tickets: [draft('s1', { title: 'Saved ticket' })], warnings: ['3 joined states split'] }))
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    expect(await screen.findByTestId('split-title-s1')).toHaveValue('Saved ticket')
    expect(m.getDesignSplit).toHaveBeenCalledWith('test', 9, 'a')
    expect(m.proposeDesignSplit).not.toHaveBeenCalled()
    expect(screen.getByTestId('finish-please-check')).toHaveTextContent('3 joined states split')
    await user.click(screen.getByTestId('split-again'))
    expect(await screen.findByTestId('split-title-t1')).toBeInTheDocument()
    expect(m.proposeDesignSplit).toHaveBeenCalledTimes(1)
  })

  it('asks before "Propose again" replaces edits, and keeps the editor when the new draft fails (#1150)', async () => {
    const user = userEvent.setup()
    m.getDesignSplit.mockResolvedValue(proposal({ tickets: [draft('s1', { title: 'Saved ticket' })] }))
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    const title = await screen.findByTestId('split-title-s1')
    await user.type(title, ' edited')
    await user.click(screen.getByTestId('split-again'))
    expect(screen.getByTestId('split-again-confirm')).toHaveTextContent('Costs up to $0.50')
    expect(m.proposeDesignSplit).not.toHaveBeenCalled()
    m.proposeDesignSplit.mockRejectedValue(new Error('boom'))
    await user.click(screen.getByTestId('split-again-yes'))
    expect(await screen.findByTestId('split-again-failed')).toHaveTextContent('your tickets are kept')
    expect(screen.getByTestId('split-title-s1')).toHaveValue('Saved ticket edited')
  })

  it('does not run the agent when the saved proposal could not be read for another reason than a 404 (#1150)', async () => {
    m.getDesignSplit.mockRejectedValue(new HttpError(500, 'disk on fire'))
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    expect(await screen.findByText('disk on fire')).toBeInTheDocument()
    expect(m.proposeDesignSplit).not.toHaveBeenCalled()
  })

  describe('a criterion that restates a decided finding (#1155)', () => {
    const criterion = 'On phone, search results show the first non-empty group tab, not an empty Spark tab'
    const flagged = (over = {}) => ({
      ticket: 's1', criterion, pin_id: 'p3', finding: 'The Spark tab is empty on phone', screen: 'Ideas page',
      line: 'left as is (screen approved): The Spark tab is empty on phone', ...over,
    })
    const saved = () => proposal({
      version: 'v1',
      tickets: [draft('s1', { body: `## Acceptance criteria\n\n- ${criterion}\n- Keep the list\n\n## Decided in the design review\n\n- ${flagged().line}\n` })],
      restated: [flagged()],
    })

    it('shows it with both actions and keeps Finish disabled until it is dropped', async () => {
      const user = userEvent.setup()
      m.getDesignSplit.mockResolvedValue(saved())
      m.checkDesignSplit.mockImplementation(async (_r: string, _n: number, body: { tickets: { body: string }[] }) => {
        const still = body.tickets[0].body.includes(`- ${criterion}`)
        return check({ restated: still ? [flagged()] : [], blockers: still ? [blocker({ kind: 'restated', ticket: 's1', criterion, message: 'restates a finding' })] : [] })
      })
      renderPage()
      await user.click(await screen.findByTestId('finish-design'))
      const box = await screen.findByTestId('split-restated')
      expect(box).toHaveTextContent(criterion)
      expect(box).toHaveTextContent('The Spark tab is empty on phone')
      expect(screen.getByTestId('restated-drop-p3')).toHaveTextContent('Drop the criterion')
      expect(screen.getByTestId('restated-reopen-p3')).toHaveTextContent('Reopen the finding')
      expect(screen.getByTestId('finish-create')).toBeDisabled()
      await user.click(screen.getByTestId('restated-drop-p3'))
      expect(screen.queryByTestId('split-restated')).not.toBeInTheDocument()
      await user.click(await createReady())
      await waitFor(() => expect(m.finishDesign).toHaveBeenCalled())
      const body = m.finishDesign.mock.calls[0][2].tickets[0].body as string
      expect(body).not.toContain(`- ${criterion}`)
      expect(body).toContain('- Keep the list')
    })

    it('reopens the finding, takes its line out of the ticket and asks the server again', async () => {
      const user = userEvent.setup()
      m.getDesignSplit.mockResolvedValue(saved())
      let reopened = false
      m.decideFinding.mockImplementation(async () => { reopened = true; return {} })
      m.checkDesignRestated.mockResolvedValue({ restated: [] })
      // reopening a finding changes the design: the list is out of date (#1416)
      m.checkDesignSplit.mockImplementation(async () => check(reopened ? { stale: true } : { restated: [flagged()], blockers: [blocker({ kind: 'restated', ticket: 's1', criterion, message: 'restates a finding' })] }))
      renderPage()
      await user.click(await screen.findByTestId('finish-design'))
      await user.click(await screen.findByTestId('restated-reopen-p3'))
      await waitFor(() => expect(m.decideFinding).toHaveBeenCalledWith('test', 9, 'a', 'v1', 'p3', { action: 'reopen' }))
      await waitFor(() => expect(screen.queryByTestId('split-restated')).not.toBeInTheDocument())
      const sent = m.checkDesignRestated.mock.calls[0][2].tickets[0].body as string
      expect(sent).not.toContain('left as is (screen approved)')
      expect(sent).toContain(criterion)
      expect(await screen.findByTestId('split-stale')).toHaveTextContent('The design changed after this list was made')
      expect(screen.getByTestId('finish-needs-fresh')).toBeInTheDocument()
      expect(screen.getByTestId('finish-create')).toBeDisabled()
    })
  })

  it('adds a ticket with a blocked-by link and the backend mark, and stops at 20 (#1221)', async () => {
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    await user.click(await screen.findByTestId('split-add'))
    expect(screen.getByTestId('split-add-confirm')).toBeDisabled() // a title first
    await user.type(screen.getByTestId('split-add-title'), 'Challenge store')
    await user.type(screen.getByTestId('split-add-body'), 'The store')
    await user.click(screen.getByTestId('split-add-backend'))
    await user.click(screen.getByTestId('split-add-block-t1'))
    await user.click(screen.getByTestId('split-add-confirm'))
    expect(screen.getByTestId('split-ticket-t3')).toBeInTheDocument()
    expect(screen.getByTestId('split-backend-t3')).toBeChecked()
    expect(screen.getByTestId('split-block-t3-t1')).toBeChecked()
    await user.click(await createReady())
    await waitFor(() => expect(m.finishDesign).toHaveBeenCalled())
    const added = m.finishDesign.mock.calls[0][2].tickets[2]
    expect(added).toMatchObject({ key: 't3', title: 'Challenge store', body: 'The store', blocked_by: ['t1'], backend: true, flows: [], requirements: [] })
  })

  it('disables Add ticket at 20 tickets (#1221)', async () => {
    m.proposeDesignSplit.mockResolvedValue(proposal({ tickets: Array.from({ length: 20 }, (_, i) => draft(`t${i + 1}`)) }))
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    expect(await screen.findByTestId('split-add')).toBeDisabled()
    expect(screen.getByTestId('split-add-full')).toBeInTheDocument()
  })

  it('asks the agent when nothing is saved for this version (#1150)', async () => {
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    expect(await screen.findByTestId('split-title-t1')).toBeInTheDocument()
    expect(m.proposeDesignSplit).toHaveBeenCalledTimes(1)
    expect(screen.queryByTestId('finish-please-check')).not.toBeInTheDocument()
  })

  it('says the dark screenshots are not in the docs PR when the design was too big (#1135)', async () => {
    const user = userEvent.setup()
    const note = 'Dark screenshots are not in the PR: the design was too big (31 MB)'
    m.getFinishGate.mockResolvedValue(gate({ docs_notice: note, dark_left_out: true, docs_bytes: 20 * 1024 * 1024 }))
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    expect(await screen.findByTestId('docs-notice')).toHaveTextContent(note)
    expect(screen.getByTestId('docs-size')).toHaveTextContent('Docs PR: 20 MB of 25 MB')
  })

  it('shows the docs PR size in the fixes list before the split (#1135)', async () => {
    const user = userEvent.setup()
    m.getFinishGate.mockResolvedValue(gate({
      can_finish: false, blockers: ['1 open question is unanswered: answer each, or set it to "Coder decides".'], open_questions: 1,
      docs_bytes: 21 * 1024 * 1024, docs_notice: 'Dark screenshots are not in the PR: the design was too big (30 MB)',
    }))
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    expect(await screen.findByTestId('popup-docs-size')).toHaveTextContent('Docs PR: 21 MB of 25 MB')
    expect(screen.getByTestId('popup-docs-notice')).toHaveTextContent('Dark screenshots are not in the PR')
  })

  it('warns when the chosen workflow has no Spec review and adds the step on a click (#940)', async () => {
    m.proposeDesignSplit.mockResolvedValue(proposal({ no_spec_review: ['default'] }))
    m.addSpecReview.mockResolvedValue({ version: 7, changed: true })
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    expect(await screen.findByTestId('no-spec-review')).toHaveTextContent('This workflow has no Spec review')
    await user.click(screen.getByTestId('add-spec-review'))
    await waitFor(() => expect(m.addSpecReview).toHaveBeenCalledWith('test', 'default'))
    await waitFor(() => expect(screen.queryByTestId('no-spec-review')).toBeNull())
  })

  it('shows no Spec review warning when the workflow has one', async () => {
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    await screen.findByTestId('split-title-t1')
    expect(screen.queryByTestId('no-spec-review')).toBeNull()
  })

  it('keeps the result on screen when finishing ends the run (the page is no longer parked)', async () => {
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    await user.click(await createReady())
    m.getDesign.mockResolvedValue({ ...studio(), status: 'succeeded' })
    m.finishDesign.mockImplementation(async () => result())
    await waitFor(() => expect(m.finishDesign).toHaveBeenCalled())
    expect(await screen.findByTestId('finish-result')).toHaveTextContent('Docs PR #30')
    await waitFor(() => expect(screen.getByTestId('design-stage')).toHaveTextContent('Run succeeded'))
    expect(screen.getByTestId('finish-result')).toBeInTheDocument()
    expect(screen.getByTestId('finish-footer').className).toContain('max-md:sticky')
  })

  it('says so when it is the one-ticket fallback and cannot be created without a title', async () => {
    m.proposeDesignSplit.mockResolvedValue(proposal({ tickets: [draft('t1')], fallback: true, paused: true }))
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    expect(await screen.findByTestId('split-fallback')).toHaveTextContent('budget is used up')
    expect(screen.queryByTestId('split-remove-t1')).not.toBeInTheDocument() // the last ticket stays
    await user.clear(screen.getByTestId('split-title-t1'))
    expect(screen.getByTestId('finish-create')).toBeDisabled()
  })

  it('lists what is missing after a partial failure and tries again', async () => {
    m.finishDesign.mockResolvedValueOnce(result({
      closed: false, errors: ['Ticket t2: GitHub refused'], items: [
        { key: 't1', number: 31, url: 'https://x/31', started: false, error: null, warning: null },
        { key: 't2', number: null, url: '', started: false, error: 'not created', warning: null },
      ],
    }))
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    await user.click(await createReady())
    expect(await screen.findByText('Not everything was created. Try again to make what is missing.')).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('GitHub refused')
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(m.finishDesign).toHaveBeenCalledTimes(2))
    expect(await screen.findByText('The design is finished.')).toBeInTheDocument()
  })

  it('shows the server error of a refused finish', async () => {
    m.finishDesign.mockRejectedValue(new Error('the design is not ready'))
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    await user.click(await createReady())
    expect(await screen.findByTestId('finish-error')).toHaveTextContent('not ready')
  })
})

function deferred<T>() {
  let resolve!: (v: T) => void
  const promise = new Promise<T>((r) => { resolve = r })
  return { promise, resolve }
}

describe('the busy states', () => {
  afterEach(() => { vi.useRealTimers() })
  const fake = () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'Date'] })
    return userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
  }

  it('shows a spinner, the usual time and the elapsed seconds while the tickets are drafted', async () => {
    const d = deferred<SplitProposal>()
    m.proposeDesignSplit.mockReturnValue(d.promise)
    const user = fake()
    renderPage()
    await screen.findByTestId('finish-design')
    // the page has been open a while before Finish is pressed: the timer must still start at 0
    act(() => { vi.advanceTimersByTime(60_000) })
    await user.click(screen.getByTestId('finish-design'))
    const loading = await screen.findByTestId('finish-loading')
    expect(loading).toHaveAttribute('aria-busy', 'true')
    expect(screen.getByTestId('finish-drafting')).toHaveTextContent('usually 15-30 s')
    expect(screen.getByTestId('finish-create')).toBeDisabled()
    expect(screen.getByTestId('finish-create')).toHaveTextContent('Drafting…')
    act(() => { vi.advanceTimersByTime(3000) })
    expect(screen.getByTestId('finish-elapsed')).toHaveTextContent('3 s')
    await act(async () => { d.resolve(proposal()) })
    expect(await screen.findByDisplayValue('Ticket t1')).toBeInTheDocument()
    expect(screen.getByTestId('finish-create')).toHaveTextContent('Create 2 tickets')
  })

  it('shows a spinner, "Creating N tickets…", the elapsed time and why it cannot be closed while finishing', async () => {
    const d = deferred<FinishResult>()
    m.finishDesign.mockReturnValue(d.promise)
    const user = fake()
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    await user.click(await createReady())
    const btn = await screen.findByTestId('finish-create')
    await waitFor(() => expect(btn).toHaveTextContent('Creating 2 tickets…'))
    expect(btn).toBeDisabled()
    expect(btn).toHaveAttribute('aria-busy', 'true')
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeDisabled()
    expect(screen.getByTestId('finish-progress')).toHaveTextContent('usually under a minute')
    expect(screen.getByTestId('finish-close-hint')).toHaveTextContent('Closing now could leave it half done')
    act(() => { vi.advanceTimersByTime(4000) })
    expect(screen.getByTestId('finish-progress-elapsed')).toHaveTextContent('4 s')
    await user.keyboard('{Escape}')
    expect(screen.getByTestId('finish-dialog')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Close' })).not.toBeInTheDocument()
    await act(async () => { d.resolve(result()) })
    expect(await screen.findByTestId('finish-result')).toBeInTheDocument()
    expect(screen.queryByTestId('finish-progress')).not.toBeInTheDocument()
  })

  it('says "Checking…" on the header button while the gate refetches after a decision', async () => {
    m.getFinishGate.mockResolvedValue(gate({ can_finish: false, blockers: ['1 finding is undecided.'] }))
    fake()
    const client = renderPage()
    await waitFor(() => expect(m.getFinishGate).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(screen.getByTestId('finish-checking')).not.toBeVisible())
    const poll = deferred<FinishGate>()
    m.getFinishGate.mockReturnValue(poll.promise)
    // the silent 5 s poll does not blink the header
    const before = m.getFinishGate.mock.calls.length
    act(() => { vi.advanceTimersByTime(5000) })
    await waitFor(() => expect(m.getFinishGate.mock.calls.length).toBeGreaterThan(before))
    expect(screen.getByTestId('finish-checking')).not.toBeVisible()
    await act(async () => { poll.resolve(gate({ can_finish: false, blockers: ['1 finding is undecided.'] })) })
    // a decision invalidates the gate query: now it says so
    const d = deferred<FinishGate>()
    m.getFinishGate.mockReturnValue(d.promise)
    act(() => { void client.invalidateQueries({ queryKey: ['repo', 'test', 'design', 9, 'option'] }) })
    expect(await screen.findByTestId('finish-checking')).toHaveTextContent('Checking…')
    expect(screen.getByTestId('finish-design')).toHaveAttribute('aria-busy', 'true')
    await act(async () => { d.resolve(gate({ can_finish: false, blockers: ['1 finding is undecided.'] })) })
    await waitFor(() => expect(screen.getByTestId('finish-checking')).not.toBeVisible())
  })
})

describe('the flows panel', () => {
  const flows = [flow('f1', 'Triage list', 'row', 'Ticket detail / triage', { kind: 'open' }), flow('f2', 'Ticket detail / triage', 'Esc', 'Triage list', { kind: 'back', ambiguous: true })]

  it('shows a transition no ticket wires, blocks Create and sends the owners once it is assigned', async () => {
    m.proposeDesignSplit.mockResolvedValue(proposal({ flows, tickets: [draft('t1', { flows: ['f1'] }), draft('t2')] }))
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    expect(await screen.findByTestId('flows-unassigned')).toHaveTextContent('Ticket detail · Esc → Triage list')
    expect(screen.getByTestId('flows-unassigned')).not.toHaveTextContent('row')
    expect(screen.getByTestId('flow-ambiguous-f2')).toBeInTheDocument()
    expect(screen.queryByTestId('flow-ambiguous-f1')).not.toBeInTheDocument()
    expect(screen.getByTestId('finish-create')).toBeDisabled()
    await user.click(screen.getByTestId('flow-owner-f2-t2'))
    expect(screen.queryByTestId('flows-problems')).not.toBeInTheDocument()
    await user.click(await createReady())
    await waitFor(() => expect(m.finishDesign).toHaveBeenCalled())
    expect(m.finishDesign.mock.calls[0][2].tickets.map((t: { flows: string[] }) => t.flows)).toEqual([['f1'], ['f2']])
  })

  it('explains a transition to check in plain text and lets the person confirm it', async () => {
    const noted = [flow('f2', 'Ticket detail / triage', 'Esc', 'Triage list', { kind: 'back', ambiguous: true, note: 'No key binding was seen' })]
    m.proposeDesignSplit.mockResolvedValue(proposal({ flows: noted, tickets: [draft('t1', { flows: ['f2'] })] }))
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    expect(await screen.findByTestId('flow-ambiguous-f2')).toHaveTextContent('Check this one')
    expect(screen.getByTestId('flow-note-f2')).toHaveTextContent('No key binding was seen')
    expect(screen.getByTestId('flows-all-ambiguous')).toBeInTheDocument()
    expect(screen.getByTestId('split-flows-count-t1')).toHaveTextContent('Wires 1 transition')
    await user.click(screen.getByTestId('flow-confirm-f2'))
    expect(screen.queryByTestId('flow-ambiguous-f2')).not.toBeInTheDocument()
  })

  it('flags a transition two tickets wire', async () => {
    m.proposeDesignSplit.mockResolvedValue(proposal({ flows, tickets: [draft('t1', { flows: ['f1', 'f2'] }), draft('t2', { flows: ['f2'] })] }))
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    expect(await screen.findByTestId('flows-doubled')).toHaveTextContent('Ticket detail · Esc → Triage list')
    expect(screen.getByTestId('finish-create')).toBeDisabled()
    await user.click(screen.getByTestId('flow-owner-f2-t2'))
    await waitFor(() => expect(screen.getByTestId('finish-create')).toBeEnabled())
  })

  it('hands the transitions of a removed ticket to the first one left', async () => {
    m.proposeDesignSplit.mockResolvedValue(proposal({ flows, tickets: [draft('t1', { flows: ['f1'] }), draft('t2', { flows: ['f2'] })] }))
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    await user.click(await screen.findByTestId('split-remove-t2'))
    expect(screen.queryByTestId('flows-problems')).not.toBeInTheDocument()
    expect(screen.getByTestId('flow-owner-f2-t1')).toBeChecked()
  })

  it('shows no panel for a design of one screen', async () => {
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    await screen.findByTestId('split-title-t1')
    expect(screen.queryByTestId('split-flows')).not.toBeInTheDocument()
  })
})

describe('several options', () => {
  beforeEach(() => {
    m.getDesign.mockResolvedValue({ ...studio(), options: [{ id: 'a', versions: ['v1'] }, { id: 'b', versions: ['v1', 'v2'] }] })
  })

  it('finishes the picked option, not the first one built (#499)', async () => {
    m.getOptionsPlan.mockResolvedValue(plan('b'))
    m.getFinishGate.mockImplementation(async (_repo: string, _n: number, option: string) =>
      option === 'b' ? gate({ review_version: 'v2' }) : gate({ can_finish: false, review_version: null, blockers: ['No review yet: press Review.'] }))
    const user = userEvent.setup()
    renderPage()
    const btn = await screen.findByTestId('finish-design')
    await waitFor(() => expect(btn).toBeEnabled())
    expect(m.getFinishGate).toHaveBeenCalledWith('test', 9, 'b')
    expect(m.getFinishGate).not.toHaveBeenCalledWith('test', 9, 'a')
    await user.click(btn)
    await screen.findByTestId('split-title-t1')
    expect(m.proposeDesignSplit).toHaveBeenCalledWith('test', 9, 'b')
  })

  it('asks to pick an option first when none is picked', async () => {
    m.getOptionsPlan.mockResolvedValue(plan(null))
    renderPage()
    expect(await screen.findByTestId('finish-blockers')).toHaveTextContent('Pick an option first.')
    expect(screen.getByTestId('finish-design')).toBeDisabled()
    expect(m.getFinishGate).not.toHaveBeenCalled()
  })
})

describe('the no-UI path', () => {
  beforeEach(() => {
    m.getBrief.mockResolvedValue(brief({ has_ui: false }))
    m.getDesign.mockResolvedValue({ ...studio(), options: [] })
  })

  it('goes from the approved brief to the split with no demo, review or gate', async () => {
    m.proposeDesignSplit.mockResolvedValue(proposal({ tickets: [draft('t1')], has_ui: false, files: ['brief.md'] }))
    const user = userEvent.setup()
    renderPage()
    const btn = await screen.findByTestId('split-into-tickets')
    await waitFor(() => expect(btn).toBeEnabled())
    expect(screen.queryByTestId('finish-design')).not.toBeInTheDocument()
    await user.click(btn)
    const docs = await screen.findByTestId('split-docs-pr')
    expect(docs).not.toBeChecked() // the brief is kept only when asked for
    await user.click(await createReady())
    await waitFor(() => expect(m.finishDesign).toHaveBeenCalled())
    expect(m.finishDesign.mock.calls[0][2].docs_pr).toBe(false)
  })

  it('waits for the brief to be approved', async () => {
    m.getBrief.mockResolvedValue(brief({ has_ui: false, approved: false }))
    renderPage()
    expect(await screen.findByTestId('split-into-tickets')).toBeDisabled()
    expect(screen.getByTestId('finish-blockers')).toHaveTextContent('Approve the brief first')
  })
})

describe('the building order', () => {
  const flows = [
    flow('f1', 'Triage list', 'row', 'Ticket detail', { kind: 'open' }),
    flow('f2', 'Ticket detail', 'Esc', 'Triage list', { kind: 'back' }),
  ]
  const screens = (name: string) => [{ screen: name, state: '' }]
  const both = () => [
    draft('t1', { title: 'List', screens: screens('Triage list'), blocked_by: ['t2'], flows: ['f1', 'f2'] }),
    draft('t2', { title: 'Detail', screens: screens('Ticket detail') }),
  ]

  it('groups the tickets into waves and finds the transitions between two of them', () => {
    expect(buildingOrder(both())).toEqual([['t2'], ['t1']])
    expect(buildingOrder([draft('a'), draft('b')])).toEqual([['a', 'b']])
    expect(pairFlows(flows, both(), 't1', 't2')).toEqual({ ids: ['f1', 'f2'], fromA: 1, fromB: 1 })
    expect(pairFlows(flows, [draft('a'), draft('b')], 'a', 'b').ids).toEqual([])
  })

  it('swaps the pair, moves both directions to the new second ticket and refuses a loop', () => {
    const swapped = swapPair(both(), flows, 't1', 't2') as SplitDraft[]
    expect(swapped.map((t) => [t.blocked_by, t.flows])).toEqual([[[], []], [['t1'], ['f1', 'f2']]])
    // t3 sits between: t2 waits for t3, t3 waits for t1, so t2 cannot run before t1... and t1 waiting for t2 is the loop
    const chain = [
      draft('t1', { screens: screens('Triage list'), blocked_by: ['t2'] }),
      draft('t2', { screens: screens('Ticket detail') }),
      draft('t3', { blocked_by: ['t1'] }),
    ]
    chain[1] = { ...chain[1], blocked_by: ['t3'] }
    expect(swapPair(chain, flows, 't2', 't1')).toBeNull()
  })

  it('shows the order and swaps it from the editor', async () => {
    m.proposeDesignSplit.mockResolvedValue(proposal({ flows, tickets: both() }))
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    expect(await screen.findByTestId('split-order-1')).toHaveTextContent('1. Detail')
    expect(screen.getByTestId('split-order-2')).toHaveTextContent('2. List')
    await user.click(screen.getByTestId('split-swap-t1-t2'))
    expect(screen.getByTestId('split-order-1')).toHaveTextContent('1. List')
    expect(screen.getByTestId('flow-owner-f1-t2')).toBeChecked()
    expect(screen.getByTestId('flow-owner-f2-t2')).toBeChecked()
    expect(screen.getByTestId('flow-owner-f1-t1')).not.toBeChecked()
    expect(screen.getByTestId('split-block-t1-t2')).toBeDisabled() // the loop is refused
  })

  it('moves both directions to the ticket that waits when a blocked-by box is ticked by hand', async () => {
    m.proposeDesignSplit.mockResolvedValue(proposal({ flows, tickets: both() }))
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    await user.click(await screen.findByTestId('split-block-t1-t2')) // untick: no order
    await user.click(screen.getByTestId('split-block-t2-t1')) // Detail now waits for List
    expect(screen.getByTestId('flow-owner-f1-t2')).toBeChecked()
    expect(screen.getByTestId('flow-owner-f2-t2')).toBeChecked()
    expect(screen.getByTestId('flow-owner-f1-t1')).not.toBeChecked()
    expect(screen.getByTestId('split-order-1')).toHaveTextContent('1. List')
  })

  it('has no order panel when no ticket waits for another', async () => {
    m.proposeDesignSplit.mockResolvedValue(proposal({ tickets: [draft('t1'), draft('t2')] }))
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    await screen.findByTestId('split-title-t1')
    expect(screen.queryByTestId('split-order')).not.toBeInTheDocument()
  })
})

const req = (id: string, text: string, over: Partial<Requirement> = {}): Requirement => ({
  id, text, kind: 'constraint', screen: null, state: null, source: 'brief: Constraints #1', ticket: null, verify: 'e2e', ...over,
})

describe('the requirements panel', () => {
  const reqs = [req('R1', 'Nav entry shows the untriaged count'), req('R2', 'Reachable from the board view', { verify: 'screenshot' })]

  it('finds the requirements no ticket owns and the ones two tickets own', () => {
    const t = [draft('a', { requirements: ['R1'] }), draft('b', { requirements: ['R1'] })]
    const p = requirementProblems(reqs, t)
    expect(p.doubled.map((r) => r.id)).toEqual(['R1'])
    expect(p.unassigned.map((r) => r.id)).toEqual(['R2'])
  })

  it('lists the unassigned ones in red, keeps Create off and sends the owners once each has one', async () => {
    m.proposeDesignSplit.mockResolvedValue(proposal({ requirements: reqs, tickets: [draft('t1', { requirements: ['R1'] }), draft('t2')] }))
    // the server's check of the tickets as they are now: a requirement nobody owns, or two tickets own
    m.checkDesignSplit.mockImplementation(async (_r: string, _n: number, body: { tickets: { requirements: string[] }[] }) => check({
      blockers: reqs.flatMap((r) => (body.tickets.filter((t) => t.requirements.includes(r.id)).length === 1 ? [] : [blocker({ requirement: r.id, message: `no ticket owns [${r.id}]` })])),
    }))
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    expect(await screen.findByTestId('requirements-unassigned')).toHaveTextContent('[R2] Reachable from the board view')
    expect(screen.getByTestId('requirement-R2')).toHaveTextContent('verify: screenshot')
    expect(screen.getByTestId('finish-create')).toBeDisabled()
    await waitFor(() => expect(screen.getByTestId('finish-needs-fix')).toHaveTextContent('1 thing to fix before Finish'))
    expect(await screen.findByTestId('finish-must-fix')).toHaveTextContent('1 thing needs you before Finish')
    await user.selectOptions(screen.getByTestId('requirement-owner-R2'), 't2')
    expect(screen.queryByTestId('requirements-problems')).not.toBeInTheDocument()
    await user.selectOptions(screen.getByTestId('requirement-owner-R1'), 't2') // moving takes it from the first ticket: never two owners
    expect(screen.getByTestId('requirement-owner-R1')).toHaveValue('t2')
    await waitFor(() => expect(screen.queryByTestId('finish-needs-fix')).not.toBeInTheDocument())
    await waitFor(() => expect(screen.getByTestId('finish-create')).toBeEnabled())
    await user.click(await createReady())
    await waitFor(() => expect(m.finishDesign).toHaveBeenCalled())
    expect(m.finishDesign.mock.calls[0][2].tickets.map((t: { requirements: string[] }) => t.requirements)).toEqual([[], ['R2', 'R1']])
  })
})

describe('the contract from the demo (#1303)', () => {
  const reqs = [req('R1', 'Mobile first'), req('R2', 'Nothing here is final design or final tech')]

  it('shows a line the split marked "not a requirement" with its reason, and Undo gives it to a ticket again', async () => {
    m.proposeDesignSplit.mockResolvedValue(proposal({
      requirements: reqs, tickets: [draft('t1', { requirements: ['R1'] }), draft('t2')],
      not_requirements: [{ id: 'R2', text: reqs[1].text, reason: 'a note about the process', owner: 't2' }],
    }))
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    expect(await screen.findByTestId('not-requirement-R2')).toHaveTextContent('Reason: a note about the process')
    expect(screen.queryByTestId('requirement-R2')).not.toBeInTheDocument() // nobody has to own it
    await waitFor(() => expect(screen.getByTestId('finish-create')).toBeEnabled())
    await user.click(screen.getByTestId('undo-not-requirement-R2'))
    expect(screen.queryByTestId('not-requirements')).not.toBeInTheDocument()
    expect(screen.getByTestId('requirement-owner-R2')).toHaveValue('t2')
    await user.click(await createReady())
    await waitFor(() => expect(m.finishDesign).toHaveBeenCalled())
    expect(m.finishDesign.mock.calls[0][2].tickets.map((t: { requirements: string[] }) => t.requirements)).toEqual([['R1'], ['R2']])
  })

  it('names what the Layout gets wrong against the demo and sends the reason the person writes; the box stays while they type', async () => {
    const wrong = "'Ideas page': the Layout leaves out the columns Ready, Closed that the demo shows"
    m.proposeDesignSplit.mockResolvedValue(proposal({ layout_problems: { 'Ideas page': [wrong] } }))
    // the check never sees the reason (so the row with the box stays); the client counts a screen with a reason as settled
    m.checkDesignSplit.mockImplementation(async () => check({ blockers: [blocker({ kind: 'facts', screen: 'Ideas page', message: wrong })] }))
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    expect(await screen.findByTestId('must-fix-facts-Ideas page')).toHaveTextContent('leaves out the columns Ready, Closed')
    expect(screen.getByTestId('finish-must-fix')).toHaveTextContent('1 thing needs you before Finish')
    await user.type(screen.getByTestId('layout-reason-Ideas page'), 'four columns')
    await waitFor(() => expect(screen.getByTestId('finish-create')).toBeEnabled())
    // past the 300 ms pause of the check, the box is still there with what was typed, and typing goes on
    const calls = m.checkDesignSplit.mock.calls.length
    await user.type(screen.getByTestId('layout-reason-Ideas page'), ' on purpose')
    expect(screen.getByTestId('layout-reason-Ideas page')).toHaveValue('four columns on purpose')
    expect(m.checkDesignSplit.mock.calls.length).toBe(calls) // the reason is not part of the check
    expect(screen.queryByText(/1 thing needs you before Finish/)).not.toBeInTheDocument()
    expect(screen.queryByTestId('finish-needs-fix')).not.toBeInTheDocument()
    await user.click(await createReady())
    await waitFor(() => expect(m.finishDesign).toHaveBeenCalled())
    expect(m.finishDesign.mock.calls[0][2].layout_overrides).toEqual({ 'Ideas page': 'four columns on purpose' })
  })

  it('counts a screen with two facts problems once, in the heading and in the footer', async () => {
    m.checkDesignSplit.mockResolvedValue(check({
      blockers: [
        blocker({ kind: 'facts', screen: 'Ideas page', message: 'leaves out the columns Ready' }),
        blocker({ kind: 'facts', screen: 'Ideas page', message: 'leaves out the tab Closed' }),
      ],
    }))
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByTestId('finish-design'))
    expect(await screen.findByTestId('finish-must-fix')).toHaveTextContent('1 thing needs you before Finish')
    expect(screen.getByTestId('finish-needs-fix')).toHaveTextContent('1 thing to fix before Finish')
    expect(screen.getByTestId('finish-create')).toBeDisabled()
  })

  it('sends no layout_overrides when no reason is written', () => {
    expect(buildFinishRequest('a', [draft('t1')], true, '', { 'Ideas page': '  ' })).not.toHaveProperty('layout_overrides')
  })
})

describe('the open questions', () => {
  const md = '# T\n\n## Open questions\n- Which label source?\n- Undo window?\n\n## Answers\n- Undo window? → Coder decides: 10 s\n'

  it('shows each question with its answer and sends an answer or "Coder decides"', async () => {
    m.getBrief.mockResolvedValue(brief({ markdown: md }))
    m.getFinishGate.mockResolvedValue(gate({ can_finish: false, blockers: ['1 open question is unanswered: answer each, or set it to "Coder decides".'], open_questions: 1 }))
    m.saveAnswers = vi.fn().mockResolvedValue(brief({ markdown: md }))
    const user = userEvent.setup()
    renderPage('/r/test/design/9?step=brief')
    expect(await screen.findByTestId('open-questions-left')).toHaveTextContent('1 needs your answer')
    expect(screen.getByTestId('finish-design')).toBeEnabled()
    expect(screen.getByTestId('question-badge-1')).toHaveTextContent('Coder decides')
    expect(screen.getByTestId('question-badge-0')).toHaveTextContent('Open')
    expect(screen.getByTestId('question-constraint-1')).toHaveValue('10 s')
    expect(screen.getByTestId('question-save-0')).toBeDisabled() // nothing to save yet
    await user.type(screen.getByTestId('question-answer-0'), 'From GitHub labels')
    await user.click(screen.getByTestId('question-save-0'))
    await waitFor(() => expect(m.saveAnswers).toHaveBeenCalled())
    expect(m.saveAnswers.mock.calls[0][2]).toEqual({
      answers: [{ question: 'Which label source?', answer: 'From GitHub labels', coder_decides: false, designer_decides: false, constraint: '' }],
    })
  })

  it('sends "Coder decides" with a constraint', async () => {
    m.getBrief.mockResolvedValue(brief({ markdown: '# T\n\n## Open questions\n- Which label source?\n' }))
    m.saveAnswers = vi.fn().mockResolvedValue(brief())
    const user = userEvent.setup()
    renderPage('/r/test/design/9?step=brief')
    await user.click(await screen.findByTestId('question-coder-0'))
    await waitFor(() => expect(m.saveAnswers).toHaveBeenCalled())
    expect(m.saveAnswers.mock.calls[0][2].answers[0]).toEqual({
      question: 'Which label source?', answer: '', coder_decides: true, designer_decides: false, constraint: '',
    })
  })

  it('disables "Designer decides" on a built design with no stored designer answer, and says why', async () => {
    m.getBrief.mockResolvedValue(brief({
      markdown: '# T\n\n## Open questions\n- Which label source?\n\n## Answers\n- Which label source? → Coder decides\n',
      surface_questions: ['Which label source?'],
    }))
    renderPage('/r/test/design/9?step=brief')
    expect(await screen.findByTestId('question-designer-0')).toBeDisabled()
    expect(screen.getByTestId('question-coder-0')).toBeDisabled()
  })

  it('keeps "Designer decides" enabled on an open question of a built design', async () => {
    m.getBrief.mockResolvedValue(brief({ markdown: '# T\n\n## Open questions\n- Which label source?\n' }))
    renderPage('/r/test/design/9?step=brief')
    expect(await screen.findByTestId('question-designer-0')).toBeEnabled()
  })

  it('sends "Designer decides" with a constraint', async () => {
    m.getBrief.mockResolvedValue(brief({ markdown: '# T\n\n## Open questions\n- Which label source?\n', designer_answers: { 'Which label source?': 'GitHub labels.' } }))
    m.saveAnswers = vi.fn().mockResolvedValue(brief())
    const user = userEvent.setup()
    renderPage('/r/test/design/9?step=brief')
    await user.click(await screen.findByTestId('question-designer-0'))
    await waitFor(() => expect(m.saveAnswers).toHaveBeenCalled())
    expect(m.saveAnswers.mock.calls[0][2].answers[0]).toEqual({
      question: 'Which label source?', answer: '', coder_decides: false, designer_decides: true, constraint: '',
    })
  })

  it('keeps the optional constraint of a Coder decides answer', async () => {
    m.getBrief.mockResolvedValue(brief({ markdown: '# T\n\n## Open questions\n- Which label source?\n\n## Answers\n- Which label source? → Coder decides\n' }))
    m.saveAnswers = vi.fn().mockResolvedValue(brief())
    const user = userEvent.setup()
    renderPage('/r/test/design/9?step=brief')
    await user.type(await screen.findByTestId('question-constraint-0'), 'keep it simple')
    await user.click(screen.getByTestId('question-constraint-save-0'))
    await waitFor(() => expect(m.saveAnswers).toHaveBeenCalled())
    expect(m.saveAnswers.mock.calls[0][2].answers[0]).toEqual({
      question: 'Which label source?', answer: '', coder_decides: true, designer_decides: false, constraint: 'keep it simple',
    })
  })

  it('answers a question of a draft brief, and "Skip for now" keeps it open', async () => {
    m.getBrief.mockResolvedValue(brief({ approved: false, markdown: '# T\n\n## Open questions\n- Which label source?\n' }))
    const user = userEvent.setup()
    renderPage('/r/test/design/9?step=brief')
    expect(await screen.findByTestId('question-badge-0')).toHaveTextContent('Open')
    await user.click(screen.getByTestId('question-skip-0'))
    expect(screen.getByTestId('question-badge-0')).toHaveTextContent('Skipped for now')
    expect(screen.getByTestId('open-questions-left')).toHaveTextContent('1 needs your answer')
  })

  it('shows nothing for a brief with no open questions', async () => {
    renderPage()
    await screen.findByTestId('finish-design')
    expect(screen.queryByTestId('open-questions')).not.toBeInTheDocument()
  })
})
