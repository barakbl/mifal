import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { toast } from 'sonner'
import { api } from '@/lib/api/client'
import type {
  BriefState, DesignOptionState, DesignVersion, FinishGate, Pin, ReviewState, Shot, ShotsState, StudioState,
} from '@/lib/api/types'
import DesignStudioPage from './DesignStudioPage'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getDesign: vi.fn(), getBrief: vi.fn(), getDesignOption: vi.fn(), listPins: vi.fn(), getScreens: vi.fn(), getDesignChat: vi.fn(), listRepos: vi.fn(),
      getDesignShots: vi.fn(), takeDesignShots: vi.fn(), getDesignReview: vi.fn(), startDesignReview: vi.fn(), decideFinding: vi.fn(), decideFindings: vi.fn(), sendDesignChat: vi.fn(), addPin: vi.fn(),
      getFinishGate: vi.fn(), setShotOverride: vi.fn(), clearShotOverride: vi.fn(),
    },
  }
})
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))
vi.mock('@/components/site-header', () => ({ SiteHeader: () => <header /> }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const studio = (over: Partial<StudioState> = {}): StudioState => ({
  ticket: '9', seq: 1, status: 'waiting', stage: 'Design studio', budget_usd: 10, spent_usd: 1, remaining_usd: 9, paused: false,
  jobs: [], options: [{ id: 'a', versions: ['v1'] }], ...over,
})
const version = (): DesignVersion => ({
  id: 'v1', kind: 'build', from_version: null, job: 'j1', cost_usd: 1, summary: '', unreached: [], shots_checked: false, created_at: '',
})
const option = (): DesignOptionState => ({ id: 'a', versions: [version()], building: null, failed: null, brief_changed: false, pending_messages: 0, approved: 0 })
const brief = (): BriefState => ({ markdown: '# T\n', has_ui: true, approved: true, comment_url: null, demos_exist: true })
const finding = (id: string, over: Partial<Pin> = {}): Pin => ({
  id, selector: '#main', rx: 0.5, ry: 0.5, text: `finding ${id}`, status: 'proposed', reason: '', created_at: '',
  source: 'ui', severity: 'should_fix', review: 'r1', fix: 'do this', screen: 'Main screen', state: 'Empty', viewport: '360', version: 'v1', bumps: 0, ...over,
})
const shot = (over: Partial<Shot> = {}): Shot => ({
  screen: 'Main screen', state: 'Empty', viewport: '360', theme: 'light', file: 'main-screen--empty.png', reached: true, ...over,
})
const shots = (over: Partial<ShotsState> = {}): ShotsState => ({ status: 'ok', error: '', shots: [], made_at: '', ...over })
const gate = (over: Partial<FinishGate> = {}): FinishGate => ({ can_finish: false, review_version: null, blockers: ['No review yet: press Review.'], ...over })
const review = (over: Partial<ReviewState> = {}): ReviewState => ({ review: null, findings: [], gate: gate(), shots: shots({ status: 'none' }), ...over })
const done = (findings: Pin[], g = gate({ review_version: 'v1', blockers: ['2 findings not decided yet: approve, reject or carry each.'] })): ReviewState => review({
  review: { id: 'r1', version: 'v1', status: 'done', reviewers: [], started_at: '', error: '', summaries: { ui: 'Looks tidy.' } },
  findings, gate: g, shots: shots(),
})

/** The review of version 1 and the changes list it left (the findings are items on the list). */
const setReview = (findings: Pin[], g?: FinishGate) => {
  m.getDesignReview.mockResolvedValue(g ? done(findings, g) : done(findings))
  m.listPins.mockResolvedValue(findings)
}

function renderPage() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>
      <MemoryRouter initialEntries={['/r/test/design/9']}>
        <Routes><Route path="/r/:repo/design/:issue" element={<DesignStudioPage />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  m.getDesign.mockResolvedValue(studio())
  m.getDesignOption.mockResolvedValue(option())
  m.getBrief.mockResolvedValue(brief())
  m.listPins.mockResolvedValue([])
  m.getScreens.mockResolvedValue({ screens: [], version: 'v1' })
  m.getDesignChat.mockResolvedValue({ messages: [], paused: false })
  m.getDesignShots.mockResolvedValue(shots({ status: 'none' }))
  m.getDesignReview.mockResolvedValue(review())
  m.getFinishGate.mockResolvedValue(gate())
})

describe('screenshots', () => {
  const all = [
    shot(), shot({ theme: 'dark' }), shot({ viewport: 'desktop' }), shot({ viewport: 'desktop', theme: 'dark' }),
    shot({ screen: 'Detail', state: '', file: 'detail--default.png', reached: false }),
  ]

  it('offers to take them when there are none', async () => {
    m.takeDesignShots.mockResolvedValue(shots({ status: 'running' }))
    renderPage()
    await userEvent.click(await screen.findByTestId('view-shots'))
    await userEvent.click(await screen.findByTestId('shots-take'))
    await waitFor(() => expect(m.takeDesignShots).toHaveBeenCalledWith('test', 9, 'a', 'v1'))
  })

  it('shows the grid for one viewport and theme at a time and flags what the demo did not show', async () => {
    m.getDesignShots.mockResolvedValue(shots({ shots: all }))
    renderPage()
    await userEvent.click(await screen.findByTestId('view-shots'))
    expect(await screen.findAllByTestId('shot')).toHaveLength(2) // 360 light: the main screen and the detail
    expect(screen.getByTestId('shots-count')).toHaveTextContent('2 shots')
    expect(screen.getAllByTestId('shot')[0].querySelector('img')).toHaveAttribute('src', expect.stringContaining('/versions/v1/screenshots/360/light/main-screen--empty.png'))
    expect(screen.getByTestId('shot-unreached')).toBeInTheDocument()
    expect(screen.getByTestId('shots-unreached-note')).toHaveTextContent('1 screen or state was not shown')
    await userEvent.click(screen.getByTestId('shots-viewport-desktop'))
    await userEvent.click(screen.getByTestId('shots-theme-dark'))
    const imgs = screen.getAllByTestId('shot').map((li) => li.querySelector('img')?.getAttribute('src') ?? '')
    expect(imgs).toHaveLength(1)
    expect(imgs[0]).toContain('/desktop/dark/main-screen--empty.png')
    expect(screen.getByTestId('shots-viewport-desktop')).toHaveAttribute('aria-pressed', 'true')
  })

  it('shows the open iPhone in light only, says so under Dark, and says when a version has none (#1377)', async () => {
    m.getDesignShots.mockResolvedValue(shots({ shots: [...all, shot({ viewport: 'iphone-open' })] }))
    renderPage()
    await userEvent.click(await screen.findByTestId('view-shots'))
    await userEvent.click(await screen.findByTestId('shots-viewport-iphone-open'))
    expect(screen.getByTestId('shots-viewport-iphone-open')).toHaveTextContent('iPhone open')
    expect(screen.getAllByTestId('shot')[0].querySelector('img')).toHaveAttribute('src', expect.stringContaining('/screenshots/iphone-open/light/main-screen--empty.png'))
    expect(screen.queryByTestId('shots-light-only-note')).not.toBeInTheDocument()
    await userEvent.click(screen.getByTestId('shots-theme-dark'))
    expect(screen.getByTestId('shots-light-only-note')).toHaveTextContent('Light only')
    expect(screen.getAllByTestId('shot')).toHaveLength(1) // the light shot, not an empty page
  })

  it('a version shot before the open iPhone existed says so and offers a retake', async () => {
    m.getDesignShots.mockResolvedValue(shots({ shots: all }))
    renderPage()
    await userEvent.click(await screen.findByTestId('view-shots'))
    await userEvent.click(await screen.findByTestId('shots-viewport-iphone-open'))
    expect(screen.getByTestId('shots-size-missing')).toHaveTextContent('Retake to add them')
    expect(screen.queryAllByTestId('shot')).toHaveLength(0)
  })

  it('opens a shot in a lightbox and retakes them', async () => {
    m.getDesignShots.mockResolvedValue(shots({ shots: all }))
    m.takeDesignShots.mockResolvedValue(shots({ status: 'running' }))
    renderPage()
    await userEvent.click(await screen.findByTestId('view-shots'))
    await userEvent.click((await screen.findAllByRole('button', { name: /Open Main screen · Empty/ }))[0])
    const box = await screen.findByTestId('shot-lightbox')
    expect(within(box).getByText('Main screen · Empty')).toBeInTheDocument()
    await userEvent.click(within(box).getByRole('button', { name: 'Close' }))
    await waitFor(() => expect(screen.queryByTestId('shot-lightbox')).not.toBeInTheDocument())
    expect(box.querySelector('[data-slot="dialog-close"]')?.className).toContain('max-md:size-11')
    await userEvent.click(await screen.findByTestId('shots-retake'))
    await waitFor(() => expect(m.takeDesignShots).toHaveBeenCalled())
  })

  it('says why there are no shots when Chromium is missing', async () => {
    m.getDesignShots.mockResolvedValue(shots({ status: 'unavailable', error: 'Chromium is not installed (install the browser with `python -m playwright install chromium`)' }))
    renderPage()
    await userEvent.click(await screen.findByTestId('view-shots'))
    expect(await screen.findByTestId('shots-unavailable')).toHaveTextContent('playwright install chromium')
  })
})

describe('the review', () => {
  it('starts on the Review button and shows progress', async () => {
    m.startDesignReview.mockResolvedValue({ id: 'r1', version: 'v1', status: 'running', reviewers: [], started_at: '', error: '', summaries: {} })
    renderPage()
    expect(await screen.findByTestId('review-none')).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('start-review'))
    await waitFor(() => expect(m.startDesignReview).toHaveBeenCalledWith('test', 9, 'a', 'v1'))
  })

  it('disables Review while one runs and at the budget cap', async () => {
    m.getDesignReview.mockResolvedValue(review({ review: { id: 'r1', version: 'v1', status: 'running', reviewers: [], started_at: '', error: '', summaries: {} } }))
    renderPage()
    expect(await screen.findByTestId('review-running')).toBeInTheDocument()
    expect(screen.getByTestId('start-review')).toBeDisabled()
  })

  it('keeps Review on while only the screenshots are being taken: the review waits for them (#1410)', async () => {
    m.getDesignReview.mockResolvedValue(review({ shots: shots({ status: 'running' }) }))
    renderPage()
    expect(await screen.findByTestId('review-running')).toHaveTextContent('Taking screenshots')
    expect(screen.getByTestId('start-review')).toBeEnabled()
  })

  it('shows a failed review with its reason', async () => {
    m.getDesignReview.mockResolvedValue(review({ review: { id: 'r1', version: 'v1', status: 'failed', reviewers: [], started_at: '', error: 'ux: the reviewer failed', summaries: {} } }))
    renderPage()
    expect(await screen.findByTestId('review-failed')).toHaveTextContent('the reviewer failed')
    expect(screen.getByTestId('start-review')).toHaveTextContent('Review again')
  })

  it('lists the findings on the changes list with their source, severity and place; approve sends the decision', async () => {
    setReview([finding('p1', { severity: 'nice_to_have' }), finding('p2', { severity: 'blocking', source: 'ux' })])
    m.decideFinding.mockResolvedValue(finding('p2', { status: 'approved' }))
    renderPage()
    expect(await screen.findByTestId('pin-source-p2')).toHaveTextContent('UX review')
    expect(screen.getByTestId('pin-p2')).toHaveTextContent('Blocking')
    expect(screen.getByTestId('pin-where-p2')).toHaveTextContent('Main screen · Empty · 360')
    expect(screen.getByTestId('pin-text-p1')).toHaveTextContent('finding p1')
    await userEvent.click(screen.getByTestId('approve-p2'))
    await waitFor(() => expect(m.decideFinding).toHaveBeenCalledWith('test', 9, 'a', 'v1', 'p2', { action: 'approve' }))
  })

  it('rejecting needs a one-line reason', async () => {
    setReview([finding('p1')])
    m.decideFinding.mockResolvedValue(finding('p1', { status: 'rejected' }))
    renderPage()
    await userEvent.click(await screen.findByTestId('reject-p1'))
    expect(screen.getByTestId('reject-confirm-p1')).toBeDisabled()
    await userEvent.type(screen.getByTestId('reject-reason-p1'), 'The spacing is on purpose')
    await userEvent.click(screen.getByTestId('reject-confirm-p1'))
    await waitFor(() => expect(m.decideFinding).toHaveBeenCalledWith('test', 9, 'a', 'v1', 'p1', { action: 'reject', reason: 'The spacing is on purpose' }))
  })

  it('shows decided findings without buttons, with the reason', async () => {
    setReview([finding('p1', { status: 'rejected', reason: 'on purpose' }), finding('p2', { status: 'approved' })])
    renderPage()
    expect(await screen.findByTestId('pin-status-p1')).toHaveTextContent('Rejected')
    expect(screen.getByTestId('pin-reason-p1')).toHaveTextContent('on purpose')
    expect(screen.getByTestId('pin-status-p2')).toHaveTextContent('Approved')
    expect(screen.queryByTestId('approve-p1')).not.toBeInTheDocument()
    expect(screen.queryByTestId('approve-p2')).not.toBeInTheDocument()
  })

  it('shows the full text of a long finding and what was said when it was raised again', async () => {
    const long = 'x'.repeat(500)
    m.listPins.mockResolvedValue([finding('p1', { text: long, bumps: 3, notes: ['said again in other words'] })])
    renderPage()
    expect(await screen.findByTestId('pin-text-p1')).toHaveTextContent(long) // not cut at 200 characters
    expect(screen.getByTestId('pin-more-p1')).toHaveTextContent('Show all')
    expect(screen.getByTestId('pin-bumps-p1')).toHaveTextContent('Raised again ×3')
    expect(screen.getByTestId('pin-notes-p1')).toHaveTextContent('said again in other words')
    expect(screen.getByTestId('pin-status-p1')).toHaveTextContent('To decide')
  })

  it('filters the list by source, severity, screen and status', async () => {
    m.listPins.mockResolvedValue([
      finding('p1', { source: 'ui', severity: 'blocking', screen: 'Main screen' }),
      finding('p2', { source: 'ux', severity: 'nice_to_have', screen: 'Detail' }),
      finding('p3', { source: 'you', status: 'approved', screen: '' }),
    ])
    renderPage()
    await screen.findByTestId('pin-p1')
    await userEvent.selectOptions(screen.getByTestId('filter-source'), 'ux')
    expect(screen.queryByTestId('pin-p1')).not.toBeInTheDocument()
    expect(screen.getByTestId('pin-p2')).toBeInTheDocument()
    await userEvent.selectOptions(screen.getByTestId('filter-source'), 'all')
    await userEvent.selectOptions(screen.getByTestId('filter-status'), 'approved')
    expect(screen.getAllByTestId(/^pin-p\d$/).map((li) => li.getAttribute('data-testid'))).toEqual(['pin-p3'])
    await userEvent.selectOptions(screen.getByTestId('filter-status'), 'all')
    await userEvent.selectOptions(screen.getByTestId('filter-severity'), 'blocking')
    expect(screen.getAllByTestId(/^pin-p\d$/).map((li) => li.getAttribute('data-testid'))).toEqual(['pin-p1'])
    await userEvent.selectOptions(screen.getByTestId('filter-severity'), 'all')
    await userEvent.selectOptions(screen.getByTestId('filter-screen'), 'Detail')
    expect(screen.getAllByTestId(/^pin-p\d$/).map((li) => li.getAttribute('data-testid'))).toEqual(['pin-p2'])
  })

  it('jumps the demo to the screen and state of an item', async () => {
    m.listPins.mockResolvedValue([finding('p1', { screen: 'Main screen', state: 'Empty list' })])
    renderPage()
    await userEvent.click(await screen.findByTestId('jump-p1'))
    expect(screen.getByTestId('demo-frame')).toHaveAttribute('src', expect.stringMatching(/#screen=main-screen&state=empty-list$/))
  })
})

describe('deciding without twenty dialogs (#500)', () => {
  const five = ['p1', 'p2', 'p3', 'p4', 'p5'].map((id) => finding(id))

  it('selects several findings and decides them in one request with one reason', async () => {
    setReview(five)
    m.decideFindings.mockResolvedValue({ decided: [], skipped: [] })
    renderPage()
    await userEvent.click(await screen.findByTestId('select-p1'))
    await userEvent.click(screen.getByTestId('select-p3'))
    expect(screen.getByTestId('bulk-count')).toHaveTextContent('2 selected')
    await userEvent.click(screen.getByTestId('bulk-reject'))
    expect(screen.getByTestId('reject-confirm-bulk')).toBeDisabled()
    await userEvent.type(screen.getByTestId('reject-reason-bulk'), 'Polish for later')
    await userEvent.click(screen.getByTestId('reject-confirm-bulk'))
    await waitFor(() => expect(m.decideFindings).toHaveBeenCalledTimes(1))
    expect(m.decideFindings).toHaveBeenCalledWith('test', 9, 'a', 'v1', { action: 'reject', pin_ids: ['p1', 'p3'], reason: 'Polish for later' })
    expect(m.decideFinding).not.toHaveBeenCalled()
  })

  it('selects all undecided findings and carries them to dev', async () => {
    setReview([...five, finding('p6', { status: 'rejected', reason: 'x' })])
    m.decideFindings.mockResolvedValue({ decided: [], skipped: [] })
    renderPage()
    await userEvent.click(await screen.findByTestId('select-all'))
    expect(screen.getByTestId('bulk-count')).toHaveTextContent('5 selected')
    expect(screen.queryByTestId('select-p6')).not.toBeInTheDocument()
    await userEvent.click(screen.getByTestId('bulk-carry'))
    await waitFor(() => expect(m.decideFindings).toHaveBeenCalledWith('test', 9, 'a', 'v1', { action: 'carry', pin_ids: ['p1', 'p2', 'p3', 'p4', 'p5'] }))
    await waitFor(() => expect(screen.queryByTestId('bulk-bar')).not.toBeInTheDocument())
  })

  it('undoes a carried or rejected finding, one at a time, with a toast', async () => {
    setReview([finding('p1', { status: 'carried' }), finding('p2', { status: 'rejected', reason: 'x' }), finding('p3', { status: 'applied' })])
    m.decideFinding.mockResolvedValue(finding('p1'))
    renderPage()
    await userEvent.click(await screen.findByTestId('undo-p1'))
    await waitFor(() => expect(m.decideFinding).toHaveBeenCalledWith('test', 9, 'a', 'v1', 'p1', { action: 'reopen' }))
    expect(toast.success).toHaveBeenCalledWith('Moved 1 change back to To decide')
    expect(screen.getByTestId('undo-p2')).toBeInTheDocument()
    expect(screen.queryByTestId('undo-p3')).not.toBeInTheDocument() // applied: final
  })

  it('selects all carried findings by the status filter and undoes them in one step', async () => {
    setReview([finding('p1', { status: 'carried' }), finding('p2', { status: 'carried' }), finding('p3', { status: 'rejected', reason: 'x' }), finding('p4')])
    m.decideFindings.mockResolvedValue({ decided: [finding('p1'), finding('p2')], skipped: [] })
    renderPage()
    await userEvent.selectOptions(await screen.findByTestId('filter-status'), 'carried')
    await userEvent.click(await screen.findByTestId('select-all-undo'))
    expect(screen.getByTestId('bulk-count')).toHaveTextContent('2 selected')
    expect(screen.queryByTestId('bulk-approve')).not.toBeInTheDocument()
    await userEvent.click(screen.getByTestId('bulk-undo'))
    await waitFor(() => expect(m.decideFindings).toHaveBeenCalledWith('test', 9, 'a', 'v1', { action: 'reopen', pin_ids: ['p1', 'p2'] }))
    expect(toast.success).toHaveBeenCalledWith('Moved 2 changes back to To decide')
  })

  it('says why a review did nothing and hides the way to start another', async () => {
    const state = done([])
    state.review = { ...state.review!, nothing_changed: true, previous: 'r1' }
    m.getDesignReview.mockResolvedValue(state)
    renderPage()
    expect(await screen.findByTestId('review-nothing-changed')).toHaveTextContent('Nothing changed since the last review. Apply the approved changes to make a new version.')
    expect(screen.getByTestId('start-review')).toBeDisabled()
  })

  it('carries one finding to dev without a reason', async () => {
    setReview([finding('p1')])
    m.decideFinding.mockResolvedValue(finding('p1', { status: 'carried' }))
    renderPage()
    await userEvent.click(await screen.findByTestId('carry-p1'))
    await waitFor(() => expect(m.decideFinding).toHaveBeenCalledWith('test', 9, 'a', 'v1', 'p1', { action: 'carry' }))
  })

  it('shows a carried finding as carried', async () => {
    setReview([finding('p1', { status: 'carried' })])
    renderPage()
    expect(await screen.findByTestId('pin-status-p1')).toHaveTextContent('Carried to dev')
  })

  it('says what the round did, with no running total', async () => {
    setReview(five, gate({ review_version: 'v1', can_finish: true, blockers: [], carried: 5 }))
    const state = done(five, gate({ review_version: 'v1', can_finish: true, blockers: [], carried: 5 }))
    m.getDesignReview.mockResolvedValue({ ...state, review: { ...state.review!, id: 'r3', findings: 2, bumped: 1, dropped: 0, previous: 'r2' } })
    renderPage()
    expect(await screen.findByTestId('review-round')).toHaveTextContent('Round 3: 2 new, 1 repeat (bumped), 0 dropped as decided')
  })

  it('lists the build warnings apart from the findings and offers a retake or a fix by the designer', async () => {
    const state = done([finding('p1')])
    state.review = { ...state.review!, warnings: ['The demo did not show Detail from its link'] }
    m.listPins.mockResolvedValue([finding('p1')])
    m.getDesignReview.mockResolvedValue(state)
    m.takeDesignShots.mockResolvedValue(shots({ status: 'running' }))
    m.addPin.mockResolvedValue({})
    renderPage()
    expect(await screen.findByTestId('review-warnings')).toHaveTextContent('not the design')
    expect(screen.getByTestId('review-warnings')).toHaveTextContent('did not show Detail')
    await userEvent.click(screen.getByTestId('retake-shots'))
    await waitFor(() => expect(m.takeDesignShots).toHaveBeenCalled())
    await userEvent.click(screen.getByTestId('ask-designer'))
    await waitFor(() => expect(m.addPin).toHaveBeenCalled())
    expect(m.sendDesignChat).not.toHaveBeenCalled()
  })
})

describe('a state without a screenshot', () => {
  const missingGate = gate({
    review_version: 'v1', blockers: ['1 state has no screenshot: Main screen · Error.'],
    missing_shots: [{ screen: 'Main screen', state: 'Error', why: 'url http://demo.invalid/index.html#screen=main-screen&state=error' }],
  })

  it('names the state and why, offers Retake and Rebuild the links, and overrides it with a reason', async () => {
    setReview([], missingGate)
    m.takeDesignShots.mockResolvedValue(shots({ status: 'running' }))
    m.addPin.mockResolvedValue({})
    m.setShotOverride.mockResolvedValue(gate({ can_finish: true }))
    renderPage()
    expect(await screen.findByTestId('missing-shot')).toHaveTextContent('Main screen · Error')
    expect(screen.getByTestId('missing-shot-why')).toHaveTextContent('state=error')
    await userEvent.click(screen.getByTestId('gate-retake'))
    await waitFor(() => expect(m.takeDesignShots).toHaveBeenCalled())
    await userEvent.click(screen.getByTestId('gate-rebuild-links'))
    await waitFor(() => expect(m.addPin).toHaveBeenCalled())
    await userEvent.click(screen.getByTestId('override-open'))
    expect(screen.getByTestId('override-save')).toBeDisabled() // a reason is required
    await userEvent.type(screen.getByTestId('override-reason'), 'not needed')
    await userEvent.click(screen.getByTestId('override-save'))
    await waitFor(() => expect(m.setShotOverride).toHaveBeenCalled())
    expect(m.setShotOverride.mock.calls[0][3]).toEqual({ screen: 'Main screen', state: 'Error', reason: 'not needed' })
  })

  it('shows an override with its reason and an Undo', async () => {
    setReview([], gate({ can_finish: true, overrides: { 'Main screen · Error': 'not needed' } }))
    m.clearShotOverride.mockResolvedValue(missingGate)
    renderPage()
    expect(await screen.findByTestId('shot-override')).toHaveTextContent('Main screen · Error: no screenshot: not needed')
    await userEvent.click(screen.getByTestId('override-undo'))
    await waitFor(() => expect(m.clearShotOverride.mock.calls[0][3]).toEqual({ screen: 'Main screen', state: 'Error' }))
  })
})

describe('Finish design', () => {
  it('is never greyed out: with a blocker it opens the popup that lists it', async () => {
    const user = userEvent.setup()
    renderPage()
    const btn = await screen.findByTestId('finish-design')
    expect(btn).toBeEnabled()
    await user.click(btn)
    expect(await screen.findByTestId('finish-popup')).toBeInTheDocument()
    expect(await screen.findByTestId('fix-other')).toHaveTextContent('No review yet')
    expect(screen.getByTestId('finish-recommended')).toBeEnabled()
  })

  it('is enabled when the gate is open, and the popup goes straight to the split', async () => {
    m.getFinishGate.mockResolvedValue(gate({ can_finish: true, review_version: 'v1', blockers: [] }))
    renderPage()
    expect(await screen.findByTestId('finish-design')).toBeEnabled()
  })

  it('is not there before a demo is built', async () => {
    m.getDesign.mockResolvedValue(studio({ options: [] }))
    renderPage()
    await screen.findByTestId('close-design')
    expect(screen.queryByTestId('finish-design')).not.toBeInTheDocument()
  })
})

describe('budget card and finish note (#768)', () => {
  it('keeps the budget card on screen on desktop while a job runs, and only then', async () => {
    m.getDesign.mockResolvedValue(studio({ jobs: [{ id: 'j1', kind: 'build', status: 'running', cost_usd: 0, cap_usd: 5 }] as never }))
    renderPage()
    expect((await screen.findByTestId('design-budget')).className).toContain('md:sticky')
    expect(screen.getByTestId('budget-chip').className).toContain('md:hidden')
  })

  it('does not stick the budget card when nothing runs', async () => {
    renderPage()
    expect((await screen.findByTestId('design-budget')).className).not.toContain('md:sticky')
  })

  it('says under the Finish button how many findings are carried into the tickets', async () => {
    m.getFinishGate.mockResolvedValue(gate({ can_finish: true, review_version: 'v1', blockers: [], carried: 2 }))
    renderPage()
    expect(await screen.findByTestId('finish-carried')).toHaveTextContent('2 non-blocking findings will be carried into the tickets.')
  })
})
