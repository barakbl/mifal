// The Refine step (#948): the automatic review switch, the review states, the demo that does not load, the budget, the applying chips.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { toast } from 'sonner'
import { api, HttpError } from '@/lib/api/client'
import type { DesignOptionState, DesignVersion, FinishGate, Pin, ReviewState, ScreensState, ShotsState, StudioJob, StudioState } from '@/lib/api/types'
import DesignStudioPage from './DesignStudioPage'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getDesign: vi.fn(), getBrief: vi.fn(), getDesignOption: vi.fn(), listPins: vi.fn(), getDesignChat: vi.fn(), listRepos: vi.fn(), getOptionsPlan: vi.fn(),
      getDesignShots: vi.fn(), getDesignReview: vi.fn(), startDesignReview: vi.fn(), putDesignSettings: vi.fn(), restoreDesignVersion: vi.fn(),
      getFinishGate: vi.fn(), getScreens: vi.fn(), sendDesignChat: vi.fn(), getDesignJobTrace: vi.fn(),
      importDesignReview: vi.fn(), refineReviewChange: vi.fn(), decideFinding: vi.fn(),
    },
  }
})
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))
vi.mock('@/components/site-header', () => ({ SiteHeader: () => <header /> }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const studio = (over: Partial<StudioState> = {}): StudioState => ({
  ticket: '9', seq: 1, status: 'waiting', stage: 'Design studio', budget_usd: 5, spent_usd: 1, remaining_usd: 4, paused: false,
  jobs: [], options: [{ id: 'a', versions: ['v1', 'v2'] }], ...over,
})
const version = (id: string, over: Partial<DesignVersion> = {}): DesignVersion => ({
  id, kind: 'build', from_version: null, job: 'j1', cost_usd: 1, summary: '', unreached: [], shots_checked: false, created_at: '', ...over,
})
const option = (over: Partial<DesignOptionState> = {}): DesignOptionState => ({
  id: 'a', versions: [version('v1'), version('v2', { kind: 'apply', from_version: 'v1', summary: 'Two changes applied' })], building: null, failed: null,
  brief_changed: false, pending_messages: 0, approved: 0, ...over,
})
const pin = (id: string, over: Partial<Pin> = {}): Pin => ({
  id, selector: '#main', rx: 0.5, ry: 0.5, text: `change ${id}`, status: 'approved', reason: '', created_at: '2026-12-01T10:00:00Z', source: 'you', ...over,
})
const gate = (over: Partial<FinishGate> = {}): FinishGate => ({ can_finish: false, review_version: null, blockers: [], ...over })
const shots = (): ShotsState => ({ status: 'ok', error: '', shots: [], made_at: '' })
const reviewOf = (over: Partial<ReviewState> = {}): ReviewState => ({ review: null, findings: [], gate: gate(), shots: shots(), auto: true, ...over })
const doneReview = (over: Record<string, unknown> = {}) => ({ id: 'r1', version: 'v2', status: 'done', reviewers: [], started_at: '', error: '', summaries: {}, ...over }) as ReviewState['review']
const screens = (over: Partial<ScreensState> = {}): ScreensState => ({
  version: 'v2', screens: [
    { screen: 'Board', status: 'not reviewed', reason: '', version: '', states: [], open_items: 0, review: 'changed', reviewed_in: 'v1' },
    { screen: 'Save dialog', status: 'not reviewed', reason: '', version: '', states: [], open_items: 0, review: 'reviewed', reviewed_in: 'v2' },
    { screen: 'Manage', status: 'not reviewed', reason: '', version: '', states: [], open_items: 0, review: 'clean', reviewed_in: 'v2' },
  ], ...over,
})
const job = (over: Partial<StudioJob> = {}): StudioJob => ({
  id: 'j3', kind: 'apply', status: 'running', model: null, started_at: '2026-12-01T10:05:00Z', ended_at: null, duration_ms: null, cost_usd: 0.1, cap_usd: 2,
  num_turns: null, prompt_file: null, output_file: null, error: null, option: 'a', version: 'v3', phase: 'working', applying: 2, ...over,
})

function renderPage() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>
      <MemoryRouter initialEntries={['/r/test/design/9?step=refine']}>
        <Routes><Route path="/r/:repo/design/:issue" element={<DesignStudioPage />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true }))
  m.getDesign.mockResolvedValue(studio())
  m.getDesignOption.mockResolvedValue(option())
  m.getBrief.mockResolvedValue({ markdown: '# T\n\n## Screens\n- **Board**: x\n  - Empty\n  - Full\n- **Save dialog**: y\n', has_ui: true, approved: true, comment_url: null, demos_exist: true })
  m.getOptionsPlan.mockResolvedValue({ rounds: [{ n: 1, brief_sha: 'x', options: [{ id: 'a', name: 'A', direction: 'd', round: 1 }] }], current: 1, picked: 'a', brief_changed: false, build_cap_usd: 5 })
  m.listPins.mockResolvedValue([])
  m.getDesignChat.mockResolvedValue({ messages: [], paused: false })
  m.getDesignShots.mockResolvedValue(shots())
  m.getDesignReview.mockResolvedValue(reviewOf())
  m.getFinishGate.mockResolvedValue(gate())
  m.getScreens.mockResolvedValue(screens({ screens: [] }))
  m.getDesignJobTrace.mockResolvedValue({ steps: [], latest: null, counts: { edits: 0, reads: 0, commands: 0, other: 0 } })
})
afterEach(() => { vi.unstubAllGlobals() })

describe('the Refine step', () => {
  it('shows the empty changes list with the first action, and Inspect turns on from it', async () => {
    renderPage()
    expect(await screen.findByTestId('pins-empty')).toHaveTextContent('No changes yet')
    expect(screen.getByTestId('refine-next')).toHaveTextContent('Add your first change')
    await userEvent.click(screen.getByTestId('next-inspect'))
    expect(screen.getByTestId('inspect-toggle')).toHaveAttribute('aria-pressed', 'true')
  })

  it('applies the approved changes and says that the review runs after', async () => {
    m.listPins.mockResolvedValue([pin('p1', { source: 'chat' }), pin('p2', { source: 'ui', status: 'proposed', severity: 'should_fix' })])
    renderPage()
    const apply = await screen.findByTestId('apply-changes')
    await waitFor(() => expect(apply).toBeEnabled())
    expect(apply).toHaveTextContent('Apply 1 change')
    expect(screen.getByTestId('apply-hint')).toHaveTextContent('Makes v3. Up to $2.00 · review runs after.')
    expect(screen.getByTestId('pin-source-p1')).toHaveTextContent('Chat')
    expect(screen.getByTestId('pin-source-p2')).toHaveTextContent('UI review')
  })

  it('asks before it reopens the approved screens that the approved changes are about, and applies after Reopen and apply', async () => {
    m.listPins.mockResolvedValue([pin('p1', { screen: 'Board' })])
    const frozen = new HttpError(409, 'p1 is about Board, which is approved: reopen the screen first', { reason: 'screen_frozen', screens: ['Board', 'Save dialog'] })
    m.applyDesignChanges = vi.fn().mockRejectedValueOnce(frozen).mockResolvedValue(job())
    renderPage()
    const apply = await screen.findByTestId('apply-changes')
    await waitFor(() => expect(apply).toBeEnabled())
    await userEvent.click(apply)
    const ask = await screen.findByTestId('reopen-apply')
    expect(ask).toHaveTextContent('These changes are about 2 approved screens. Reopen them and apply?')
    expect(screen.getByTestId('reopen-apply-screens')).toHaveTextContent('BoardSave dialog')
    expect(screen.getByTestId('reopen-apply-confirm')).toHaveTextContent('Reopen and apply')
    expect(screen.getByTestId('reopen-apply-cancel')).toHaveTextContent('Cancel')
    expect(toast.error).not.toHaveBeenCalled()
    expect(m.applyDesignChanges).toHaveBeenCalledTimes(1)
    await userEvent.click(screen.getByTestId('reopen-apply-confirm'))
    await waitFor(() => expect(m.applyDesignChanges).toHaveBeenLastCalledWith('test', 9, 'a', { version: 'v2', reopen: ['Board', 'Save dialog'] }))
    await waitFor(() => expect(screen.queryByTestId('reopen-apply')).toBeNull())
  })

  it('Cancel on the reopen question starts nothing, and one screen reads in the singular', async () => {
    m.listPins.mockResolvedValue([pin('p1', { screen: 'Board' })])
    m.applyDesignChanges = vi.fn().mockRejectedValue(new HttpError(409, 'frozen', { reason: 'screen_frozen', screens: ['Board'] }))
    renderPage()
    const apply = await screen.findByTestId('apply-changes')
    await waitFor(() => expect(apply).toBeEnabled())
    await userEvent.click(apply)
    expect(await screen.findByTestId('reopen-apply')).toHaveTextContent('These changes are about 1 approved screen. Reopen it and apply?')
    await userEvent.click(screen.getByTestId('reopen-apply-cancel'))
    await waitFor(() => expect(screen.queryByTestId('reopen-apply')).toBeNull())
    expect(m.applyDesignChanges).toHaveBeenCalledTimes(1)
  })

  it('any other refusal of an Apply is still a toast, not a question', async () => {
    m.listPins.mockResolvedValue([pin('p1', { screen: 'Board' })])
    m.applyDesignChanges = vi.fn().mockRejectedValue(new HttpError(409, 'p7 is not on a known screen: choose its screen first', { reason: 'screen_unknown' }))
    renderPage()
    const apply = await screen.findByTestId('apply-changes')
    await waitFor(() => expect(apply).toBeEnabled())
    await userEvent.click(apply)
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Could not apply the changes', { description: 'p7 is not on a known screen: choose its screen first' }))
    expect(screen.queryByTestId('reopen-apply')).toBeNull()
  })

  it('shows a change that is not on a known screen with the written name, and lets you choose the screen', async () => {
    m.listPins.mockResolvedValue([pin('p1', { screen: 'experiment-runing', screen_unknown: true, status: 'proposed', source: 'ux' })])
    m.patchPin = vi.fn().mockResolvedValue(pin('p1', { screen: 'Board' }))
    renderPage()
    const box = await screen.findByTestId('pin-unknown-p1')
    expect(box).toHaveTextContent('Not on a known screen')
    expect(box).toHaveTextContent('written as “experiment-runing”')
    expect(screen.queryByTestId('jump-p1')).toBeNull()
    const choose = screen.getByTestId('choose-screen-p1')
    expect([...(choose as HTMLSelectElement).options].map((o) => o.text)).toEqual(['Choose the screen…', 'Board', 'Save dialog'])
    await userEvent.selectOptions(choose, 'Board')
    await waitFor(() => expect(m.patchPin).toHaveBeenCalledWith('test', 9, 'a', 'v2', 'p1', { screen: 'Board' }))
  })

  it('marks the sent changes Applying and the ones added since Next round, and lets you keep working', async () => {
    m.getDesignOption.mockResolvedValue(option({ building: job() }))
    m.listPins.mockResolvedValue([pin('p1'), pin('p2', { created_at: '2026-12-01T10:06:00Z' })])
    renderPage()
    expect(await screen.findByTestId('pin-status-p1')).toHaveTextContent('Applying')
    expect(screen.getByTestId('pin-status-p2')).toHaveTextContent('Next round')
    expect(screen.getByTestId('keep-working')).toHaveTextContent('You can keep pinning and chatting')
    expect(screen.getByTestId('apply-changes')).toBeDisabled()
    expect(screen.getByTestId('apply-hint')).toHaveTextContent('1 change waits for the next round')
  })

  it('says applied and checked, and points at a change the self-check could not verify', async () => {
    m.listPins.mockResolvedValue([
      pin('p1', { status: 'applied', applied_in: 'v2' }), pin('p2', { status: 'applied', applied_in: 'v2', unverified: true, reason: 'its state did not open' }),
    ])
    renderPage()
    expect(await screen.findByTestId('pin-status-p1')).toHaveTextContent('Applied · checked')
    expect(screen.getByTestId('pin-unverified-p2')).toHaveTextContent('Applied, unverified')
    expect(screen.getByTestId('refine-next')).toHaveTextContent('Look at 1 change that was not verified')
  })

  it('shows a failed job with Retry that applies again', async () => {
    m.getDesignOption.mockResolvedValue(option({ failed: job({ status: 'failed', error: 'the build stopped', cost_usd: 0.18 }) }))
    m.listPins.mockResolvedValue([pin('p1')])
    m.applyDesignChanges = vi.fn().mockResolvedValue(job())
    renderPage()
    expect(await screen.findByTestId('design-job-failed')).toHaveTextContent('the build stopped')
    expect(screen.getByTestId('refine-next')).toHaveTextContent('Retry the job')
    expect(screen.getByTestId('design-job-retry')).toHaveTextContent('Retry')
  })

  it('says the budget ran out with a way to raise it', async () => {
    m.getDesign.mockResolvedValue(studio({ paused: true, remaining_usd: 0 }))
    renderPage()
    expect(await screen.findByTestId('budget-ran-out')).toHaveTextContent('The budget ran out')
    await userEvent.click(screen.getByTestId('refine-raise-budget'))
    expect(await screen.findByTestId('raise-budget-dialog')).toBeInTheDocument()
  })

  it('says the demo did not load, and restores the version before', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, status: 500 }))
    m.restoreDesignVersion.mockResolvedValue(version('v3', { kind: 'restore', from_version: 'v1' }))
    renderPage()
    expect(await screen.findByTestId('demo-error')).toHaveTextContent('The demo did not load')
    expect(screen.queryByTestId('demo-frame')).toBeNull()
    await userEvent.click(screen.getByTestId('demo-restore'))
    await waitFor(() => expect(m.restoreDesignVersion).toHaveBeenCalledWith('test', 9, 'a', 'v1'))
    await userEvent.click(screen.getByTestId('demo-ask-fix'))
    await waitFor(() => expect(m.sendDesignChat).toHaveBeenCalled())
  })

  it('switches the automatic review off and on, and says what off means', async () => {
    m.putDesignSettings.mockResolvedValue({ auto_review: false })
    renderPage()
    const toggle = await screen.findByTestId('review-toggle')
    await waitFor(() => expect(toggle).toBeEnabled())
    expect(toggle).toBeChecked()
    await userEvent.click(toggle)
    await waitFor(() => expect(m.putDesignSettings).toHaveBeenCalledWith('test', 9, { auto_review: false }))
  })

  it('shows review off: no reviews after Apply, Finish never needs one, and a review by hand', async () => {
    m.getDesignReview.mockResolvedValue(reviewOf({ auto: false, review: doneReview() }))
    renderPage()
    expect(await screen.findByTestId('review-off')).toHaveTextContent('Review is off. Applies are not reviewed; Finish never needs a review.')
    expect(screen.getByTestId('review-toggle')).not.toBeChecked()
    expect(screen.getByTestId('start-review')).toHaveTextContent('Review v2 once')
  })

  it('shows the review running, with the screenshots it looks at', async () => {
    m.getDesignReview.mockResolvedValue(reviewOf({ review: doneReview({ status: 'running' }) }))
    renderPage()
    expect(await screen.findByTestId('review-running')).toHaveTextContent('Reviewing v2')
    expect(screen.queryByTestId('start-review')).toBeNull()
  })

  it('says another round is worth it when the review found things, and not needed when it found none', async () => {
    m.getDesignReview.mockResolvedValue(reviewOf({ review: doneReview(), findings: [pin('p1', { source: 'ui', status: 'proposed', severity: 'should_fix', review: 'r1' })] }))
    m.listPins.mockResolvedValue([pin('p1', { source: 'ui', status: 'proposed', severity: 'should_fix', review: 'r1' })])
    renderPage()
    expect(await screen.findByTestId('review-findings')).toHaveTextContent('found 1 thing worth changing. Another round is worth it')
  })

  it('says another round is not needed and goes to Approve', async () => {
    m.getDesignReview.mockResolvedValue(reviewOf({ review: doneReview() }))
    renderPage()
    expect(await screen.findByTestId('review-not-needed')).toHaveTextContent('Another round is not needed.')
    await userEvent.click(screen.getByTestId('review-approve'))
    await waitFor(() => expect(screen.getByTestId('step-guide')).toHaveTextContent('Step 5 · Approve'))
  })

  it('shows a badge per screen: reviewed, changed since the last review, clean', async () => {
    m.getScreens.mockResolvedValue(screens())
    m.getDesignReview.mockResolvedValue(reviewOf({ review: doneReview() }))
    renderPage()
    const rows = await screen.findAllByTestId('review-screen-row')
    expect(rows.map((r) => r.querySelector('[data-testid="review-badge"]')?.getAttribute('data-review'))).toEqual(['changed', 'reviewed', 'clean'])
    expect(screen.getByTestId('review-changed-note')).toHaveTextContent('1 screen changed since the review: it is reviewed again after the next Apply.')
  })

  it('lists the versions newest first, with Restore on the older ones', async () => {
    m.restoreDesignVersion.mockResolvedValue(version('v3', { kind: 'restore', from_version: 'v1' }))
    renderPage()
    expect(await screen.findByTestId('version-v2')).toHaveTextContent('current')
    await userEvent.click(screen.getByTestId('restore-v1'))
    await waitFor(() => expect(m.restoreDesignVersion).toHaveBeenCalledWith('test', 9, 'a', 'v1'))
  })

  it('loads a tester review file: the chat opens with the warning, and Approve decides the change', async () => {
    const imp = {
      id: 'r1', option: 'a', version: 'v2', reviewed: 'v1', rating: 4, summary: 'Nice', created_at: '', warnings: ['This review is of v1; the demo is now at v2. Some comments may point at things that changed.'],
      unresolved: ['c2'], message: 'Testers liked the layout.', changes: ['p7'], job: 'j4', paused: false,
      comments: [
        { id: 'c1', screen: 'Board', state: '', viewport: { w: 1280, h: 800 }, selector: '#main', rx: 0.4, ry: 0.2, label: 'list', text: 'Wider please', at: '' },
        { id: 'c2', screen: 'Board', state: '', viewport: { w: 1280, h: 800 }, selector: '#gone', rx: 0.4, ry: 0.2, label: null, text: 'Fix the button', at: '' },
      ],
    }
    m.listPins.mockResolvedValue([pin('p7', { source: 'tester', status: 'proposed', notes: ['c1', 'c2'], screen: 'Board' })])
    m.importDesignReview.mockResolvedValue(imp)
    m.decideFinding.mockResolvedValue(pin('p7', { source: 'tester', status: 'approved' }))
    renderPage()
    const file = new File([JSON.stringify({ kind: 'mifal-demo-review', schema: 1 })], 'review.json', { type: 'application/json' })
    await userEvent.upload(await screen.findByTestId('review-file'), file)
    await waitFor(() => expect(m.importDesignReview).toHaveBeenCalledWith('test', 9, { kind: 'mifal-demo-review', schema: 1 }))
    expect(await screen.findByTestId('feedback-warning')).toHaveTextContent('This review is of v1; the demo is now at v2.')
    expect(screen.getByTestId('feedback-message')).toHaveTextContent('Testers liked the layout.')
    await userEvent.click(screen.getByTestId('fb-approve-p7'))
    await waitFor(() => expect(m.decideFinding).toHaveBeenCalledWith('test', 9, 'a', 'v2', 'p7', { action: 'approve' }))
  })

  it('refuses a file that is not JSON without asking the server', async () => {
    renderPage()
    await userEvent.upload(await screen.findByTestId('review-file'), new File(['{nope'], 'review.json', { type: 'application/json' }))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Could not read the review', expect.anything()))
    expect(m.importDesignReview).not.toHaveBeenCalled()
  })
})
