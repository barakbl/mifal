import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api, HttpError } from '@/lib/api/client'
import type {
  BriefState, DesignOptionState, FinishGate, FinishResult, OptionsPlan, ReviewState, SplitBlocker, SplitCheck, SplitDraft, SplitProposal, StudioState,
} from '@/lib/api/types'
import DesignStudioPage from './DesignStudioPage'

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


const open = async (user: ReturnType<typeof userEvent.setup>) => {
  renderPage()
  await user.click(await screen.findByTestId('finish-design'))
  await screen.findByTestId('finish-checks')
}

describe('the three groups of the Finish dialog (#1416)', () => {
  it('shows what must be fixed (with its fix), what to check and the notes folded, with the right counts', async () => {
    m.proposeDesignSplit.mockResolvedValue(proposal({ warnings: ['R7 has no clear owner: check the ticket that got it'], notes: ['3 joined states split', '1 state had no ticket: added to t2'] }))
    m.checkDesignSplit.mockResolvedValue(check({
      blockers: [
        blocker({ kind: 'owner', requirement: 'R7', message: 'no ticket owns [R7] Cost shows', suggest: 't2' }),
        blocker({ kind: 'criteria', ticket: 't1', requirement: 'R8', criterion: 'Shows [R8]', message: 'criterion names [R8]', suggest: 't1' }),
        blocker({ kind: 'screenshots', message: 'Missing: [R9] Plan' }),
      ],
    }))
    const user = userEvent.setup()
    await open(user)
    expect(await screen.findByTestId('finish-must-fix')).toHaveTextContent('3 things need you before Finish')
    expect(screen.getByTestId('finish-please-check')).toHaveTextContent('1 to look at, none stops Finish')
    const notes = screen.getByTestId('finish-notes') as HTMLDetailsElement
    expect(notes).toHaveTextContent('Notes (2)')
    expect(notes.open).toBe(false) // folded
    expect(screen.queryByText('We fixed the draft to match your brief:')).not.toBeInTheDocument()
    expect(screen.queryByTestId('finish-ready')).not.toBeInTheDocument()
    expect(screen.getByTestId('finish-needs-fix')).toHaveTextContent('3 things to fix before Finish')
    expect(screen.getByTestId('finish-create')).toBeDisabled()
    expect(screen.getByTestId('fix-give-R7')).toHaveTextContent('Give to #2 Ticket t2')
    expect(screen.getByTestId('fix-drop-ref-R8')).toBeInTheDocument()
    expect(screen.getByTestId('fix-retake')).toHaveTextContent('Retake screenshots')
  })

  it('says "Ready to create 2 tickets" with nothing to fix and sends the list it was made from', async () => {
    m.proposeDesignSplit.mockResolvedValue(proposal({ version: 'v3', fingerprint: 'fp1' }))
    const user = userEvent.setup()
    await open(user)
    expect(await screen.findByTestId('finish-ready')).toHaveTextContent('Ready to create 2 tickets')
    expect(screen.queryByTestId('finish-must-fix')).not.toBeInTheDocument()
    expect(m.checkDesignSplit.mock.calls[0][2]).toMatchObject({ option: 'a', version: 'v3', fingerprint: 'fp1' })
    await user.click(await createReady())
    await waitFor(() => expect(m.finishDesign).toHaveBeenCalled())
    expect(m.finishDesign.mock.calls[0][2]).toMatchObject({ version: 'v3', fingerprint: 'fp1' })
  })

  it('"Give to #2" gives the requirement to that ticket in place, and the check is asked again', async () => {
    const reqs = [{ id: 'R7', text: 'Cost shows', kind: 'data' as const, screen: null, state: null, source: 'brief', ticket: null, verify: 'e2e' as const }]
    m.proposeDesignSplit.mockResolvedValue(proposal({ requirements: reqs }))
    m.checkDesignSplit.mockImplementation(async (_r: string, _n: number, body: { tickets: { key: string; requirements: string[] }[] }) => check({
      blockers: body.tickets.some((t) => t.requirements.includes('R7')) ? [] : [blocker({ requirement: 'R7', message: 'no ticket owns [R7] Cost shows', suggest: 't2' })],
    }))
    const user = userEvent.setup()
    await open(user)
    await user.click(await screen.findByTestId('fix-give-R7'))
    expect(await screen.findByTestId('finish-ready')).toBeInTheDocument()
    expect(screen.getByTestId('requirement-owner-R7')).toHaveValue('t2')
    await user.click(await createReady())
    await waitFor(() => expect(m.finishDesign).toHaveBeenCalled())
    expect(m.finishDesign.mock.calls[0][2].tickets.map((t: { requirements: string[] }) => t.requirements)).toEqual([[], ['R7']])
  })

  it('"Drop from the criterion" takes the reference out of the ticket text only', async () => {
    const body = '## Acceptance criteria\n\n- The Plan step shows [R32], [R33] and [R34]\n- Keep the list\n'
    m.proposeDesignSplit.mockResolvedValue(proposal({ tickets: [draft('t1', { body }), draft('t2')] }))
    m.checkDesignSplit.mockImplementation(async (_r: string, _n: number, req: { tickets: { body: string }[] }) => check({
      blockers: req.tickets[0].body.includes('[R33]') ? [blocker({ kind: 'criteria', ticket: 't1', requirement: 'R33', criterion: 'The Plan step shows [R32], [R33] and [R34]', message: 'names [R33]', suggest: 't1' })] : [],
    }))
    const user = userEvent.setup()
    await open(user)
    await user.click(await screen.findByTestId('fix-drop-ref-R33'))
    await waitFor(() => expect(screen.getByTestId('split-body-t1')).toHaveValue('## Acceptance criteria\n\n- The Plan step shows [R32] and [R34]\n- Keep the list\n'))
    expect(await screen.findByTestId('finish-ready')).toBeInTheDocument()
  })

  it('"Edit ticket" goes to the text of the ticket and focuses it', async () => {
    m.checkDesignSplit.mockResolvedValue(check({ blockers: [blocker({ kind: 'layout', ticket: 't2', screen: 'Plan', message: "ticket 't2' has no Layout for 'Plan'" })] }))
    const user = userEvent.setup()
    await open(user)
    await user.click(await screen.findByRole('button', { name: 'Edit ticket' }))
    expect(screen.getByTestId('split-body-t2')).toHaveFocus()
  })

  it('"Retake screenshots" waits for the screenshots, then asks for the check again', async () => {
    let missing = true
    // the shots are taken in the background: the POST answers "running", and the poll later says "ok"
    m.takeDesignShots.mockImplementation(async () => ({ status: 'running', error: '', shots: [], made_at: '' }))
    m.getDesignShots.mockImplementation(async () => { missing = false; return { status: 'ok', error: '', shots: [], made_at: '' } })
    m.checkDesignSplit.mockImplementation(async () => check({ blockers: missing ? [blocker({ kind: 'screenshots', message: 'Missing: [R9] Plan' })] : [] }))
    const user = userEvent.setup()
    await open(user)
    await user.click(await screen.findByTestId('fix-retake'))
    await waitFor(() => expect(m.takeDesignShots).toHaveBeenCalledWith('test', 9, 'a', expect.any(String)))
    expect(await screen.findByTestId('fix-retake')).toHaveTextContent('Taking the screenshots…')
    expect(await screen.findByTestId('finish-ready', undefined, { timeout: 8000 })).toBeInTheDocument()
  }, 15_000)

  it('counts an empty title as something to fix', async () => {
    const user = userEvent.setup()
    await open(user)
    await user.clear(await screen.findByTestId('split-title-t2'))
    const box = await screen.findByTestId('finish-must-fix')
    expect(box).toHaveTextContent('1 thing needs you before Finish')
    expect(within(box).getByTestId('fix-title-2')).toBeInTheDocument()
    expect(screen.getByTestId('finish-create')).toBeDisabled()
  })
})

describe('a list that is out of date (#1416)', () => {
  it('says the design changed, switches Finish off with the reason and keeps the person\'s titles when the list is made again', async () => {
    let stale = true
    m.proposeDesignSplit.mockResolvedValueOnce(proposal({ fingerprint: 'old', tickets: [draft('t1', { body: 'old text', screens: [{ screen: 'Plan', state: '' }] }), draft('t2')] }))
    m.proposeDesignSplit.mockResolvedValueOnce(proposal({
      fingerprint: 'new', umbrella_title: 'Design: Settings 2',
      tickets: [draft('a1', { title: 'Plan step', body: 'new text', screens: [{ screen: 'Plan', state: '' }] }), draft('a2', { title: 'Ticket t2' })],
    }))
    m.checkDesignSplit.mockImplementation(async (_r: string, _n: number, body: { fingerprint?: string }) => check({ stale: stale && body.fingerprint === 'old' }))
    const user = userEvent.setup()
    await open(user)
    expect(await screen.findByTestId('split-stale')).toHaveTextContent('The design changed after this list was made')
    expect(screen.getByTestId('finish-needs-fresh')).toHaveTextContent('make the list again')
    expect(screen.getByTestId('finish-create')).toBeDisabled()
    expect(screen.queryByTestId('finish-ready')).not.toBeInTheDocument()
    // edits before: a title and a body (the person's old tickets are t1 and t2)
    const title = screen.getByTestId('split-title-t2')
    await user.clear(title)
    await user.type(title, 'My second title')
    await user.type(screen.getByTestId('split-body-t1'), ' and my words')
    stale = false
    await user.click(screen.getByTestId('split-stale-again'))
    await waitFor(() => expect(m.proposeDesignSplit).toHaveBeenCalledTimes(2))
    expect(await screen.findByTestId('split-title-a2')).toHaveValue('My second title') // the person's title is kept
    expect(screen.getByTestId('split-body-a1')).toHaveValue('new text') // the body is the new one…
    const notice = await screen.findByTestId('split-merge-notice') // …and the notice says what was not kept
    expect(notice).toHaveTextContent('Your changes to the text of')
    await user.click(screen.getByTestId('use-my-text-a1'))
    expect(screen.getByTestId('split-body-a1')).toHaveValue('old text and my words')
    expect(screen.queryByTestId('split-merge-notice')).not.toBeInTheDocument()
    expect(screen.getByTestId('split-umbrella')).toHaveValue('Design: Settings 2')
    expect(screen.queryByTestId('split-stale')).not.toBeInTheDocument()
    expect(await screen.findByTestId('finish-ready')).toBeInTheDocument()
  })

  it('shows the banner when Finish itself answers 409 stale_split', async () => {
    m.finishDesign.mockRejectedValue(new HttpError(409, 'The design changed after this list was made. next: make the list again.', { detail: 'x', reason: 'stale_split' }))
    const user = userEvent.setup()
    await open(user)
    await user.click(await createReady())
    expect(await screen.findByTestId('split-stale')).toBeInTheDocument()
    expect(screen.getByTestId('finish-create')).toBeDisabled()
  })
})

describe('Finish shows only what needs the person (#1503)', () => {
  const reqs = (n: number, over: Partial<SplitProposal['requirements'][number]> = {}) => Array.from({ length: n }, (_, i) => ({
    id: `R${i + 1}`, text: `Requirement ${i + 1}`, kind: 'data' as const, screen: null, state: null, source: 'brief: Data shown', ticket: null, verify: 'screenshot' as const, ...over,
  }))
  const owning = (n: number) => [
    draft('t1', { requirements: Array.from({ length: n }, (_, i) => `R${i + 1}`).filter((_, i) => i % 2 === 0) }),
    draft('t2', { blocked_by: ['t1'], requirements: Array.from({ length: n }, (_, i) => `R${i + 1}`).filter((_, i) => i % 2 === 1) }),
  ]

  it('says "Nothing needs you" and folds 140 settled requirements, 25 equal overlaps and the warnings', async () => {
    const notes = Array.from({ length: 25 }, (_, i) => `overlap on "Picture ${i + 1}" at 360: it covers "Menu"`)
    m.proposeDesignSplit.mockResolvedValue(proposal({
      tickets: owning(140), requirements: reqs(140), warnings: ['a', 'b', 'c'], notes: ['3 criteria repaired', ...notes],
    }))
    const user = userEvent.setup()
    await open(user)
    expect(await screen.findByTestId('finish-needs-you')).toHaveTextContent('Nothing needs you')
    expect(screen.getByTestId('finish-ready')).toHaveTextContent('Ready to create 2 tickets')
    const req = screen.getByTestId('split-requirements') as HTMLDetailsElement
    expect(req).toHaveTextContent('140 requirements, all have a ticket')
    expect(req.open).toBe(false)
    expect(within(req).getByTestId('requirement-owner-R7')).toBeInTheDocument() // the list and its pickers are inside
    const warn = screen.getByTestId('finish-please-check') as HTMLDetailsElement
    expect(warn).toHaveTextContent('3 to look at, none stops Finish')
    expect(warn.open).toBe(false)
    const grouped = within(screen.getByTestId('finish-notes')).getAllByTestId('finish-note-group')
    expect(grouped).toHaveLength(1)
    expect(grouped[0]).toHaveTextContent('25 times')
    expect(within(grouped[0]).getAllByRole('listitem')).toHaveLength(25)
    expect(screen.getByTestId('finish-create')).toBeEnabled()
  })

  it('does not count a requirement about the split itself as missing a ticket', async () => {
    m.proposeDesignSplit.mockResolvedValue(proposal({ tickets: owning(4), requirements: [...reqs(4), ...reqs(1, { id: 'R5', split_check: true })] }))
    const user = userEvent.setup()
    await open(user)
    expect(await screen.findByTestId('finish-needs-you')).toHaveTextContent('Nothing needs you')
    expect(screen.getByTestId('split-requirements')).toHaveTextContent('4 requirements, all have a ticket')
    expect(screen.getByTestId('requirement-split-check-R5')).toHaveTextContent('Finish checks this itself')
    expect(screen.queryByTestId('requirement-owner-R5')).not.toBeInTheDocument()
  })

  it('lists a gap at the top, and opens its fold, when the check could not run', async () => {
    m.checkDesignSplit.mockRejectedValue(new HttpError(500, 'boom'))
    m.proposeDesignSplit.mockResolvedValue(proposal({ tickets: owning(2).map((t) => ({ ...t, requirements: t.key === 't1' ? ['R1'] : [] })), requirements: reqs(2) }))
    const user = userEvent.setup()
    await open(user)
    expect(await screen.findByTestId('finish-needs-you')).toHaveTextContent('1 thing needs you before Finish')
    expect(screen.getByTestId('finish-must-fix')).toHaveTextContent('No ticket owns [R2]')
    expect((screen.getByTestId('split-requirements') as HTMLDetailsElement).open).toBe(true)
    expect(screen.getByTestId('finish-create')).toBeDisabled()
  })
})
