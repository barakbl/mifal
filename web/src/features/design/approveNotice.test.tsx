// #1410: the Approve step says what to do next (run the review first, wait for the screenshots, take them) and keeps the
// server's reason when an approval fails. The API is stubbed: no browser, no model.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { FinishGate, ScreenStatus, ScreensState } from '@/lib/api/types'
import { ApproveGrid } from './ApproveGrid'
import { FinishPopup } from './FinishPopup'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getScreens: vi.fn(), getFinishGate: vi.fn(), approveScreen: vi.fn(), reopenScreen: vi.fn(), setShotOverride: vi.fn(), clearShotOverride: vi.fn(),
      decideFindings: vi.fn(), decideFinding: vi.fn(), getBrief: vi.fn(), startDesignReview: vi.fn(), takeDesignShots: vi.fn(), getDesignReview: vi.fn(), getDesignShots: vi.fn(),
    },
  }
})
const toast = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn(), info: vi.fn() }))
vi.mock('sonner', () => ({ toast: Object.assign(vi.fn(), toast) }))
vi.mock('./FinishDialog', () => ({ FinishDialog: ({ open }: { open: boolean }) => (open ? <div data-testid="split-stub" /> : null) }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const MISSING = 'Experiment list has no screenshots yet: run the review first, or take the screenshots'
const scr = (screen: string, reached = true, p: Partial<ScreenStatus> = {}): ScreenStatus => ({
  screen, status: 'not reviewed', reason: '', version: 'v1', open_items: 0,
  states: [{ state: 'Empty', file: reached ? `${screen}.png` : '', reached, override: '' }], ...p,
})
const gate = (p: Partial<FinishGate> = {}): FinishGate => ({ can_finish: false, review_version: null, blockers: [], ...p })
let state: ScreensState
let client: QueryClient

/** The screens list of an option that has its screenshots but was never reviewed. */
const never = (p: Partial<ScreensState> = {}): ScreensState => ({
  version: 'v1', screens: [scr('Experiment list'), scr('Detail')], shots_status: 'ok', shots_error: '', reviewed: false, review_running: false, review_error: '', ...p,
})
const noShots = (shots_status: ScreensState['shots_status'], shots_error = ''): ScreensState =>
  never({ shots_status, shots_error, screens: [scr('Experiment list', false), scr('Detail', false)] })

function wrap(ui: React.ReactNode) {
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/r/test']}><Routes><Route path="/r/:repo" element={ui} /></Routes></MemoryRouter>
    </QueryClientProvider>,
  )
}
const grid = (p: Partial<Parameters<typeof ApproveGrid>[0]> = {}) =>
  wrap(<ApproveGrid number={9} option="c" version="v1" editable lockedReason={null} label="Option C" {...p} />)
const refresh = () => act(async () => { await client.invalidateQueries() })

beforeEach(() => {
  vi.clearAllMocks()
  state = never()
  m.getScreens.mockImplementation(async () => state)
  m.getFinishGate.mockResolvedValue(gate())
  m.approveScreen.mockImplementation(async (_r: string, _n: number, _o: string, name: string) => {
    state = { ...state, screens: state.screens.map((s) => (s.screen === name ? { ...s, status: 'approved' as const } : s)) }
    return state
  })
  m.startDesignReview.mockResolvedValue({ id: 'r1', version: 'v1', status: 'running' })
  m.takeDesignShots.mockResolvedValue({ status: 'running', error: '', shots: [], made_at: '', unreached: [] })
})

describe('an option that was never reviewed', () => {
  it('says the review comes first, with Run review and a quieter Approve without a review', async () => {
    grid()
    expect(await screen.findByTestId('notice-unreviewed')).toHaveTextContent('Option C was not reviewed yet. Run the review first: it checks every screen and takes the screenshots.')
    expect(screen.getByTestId('notice-run-review')).toHaveTextContent('Run review · up to $3')
    expect(screen.getByTestId('notice-approve-without')).toHaveTextContent('Approve without a review (2)')
    expect(screen.getByTestId('approve-all')).toBeEnabled() // advised, not forced
  })

  it('Run review starts the review, and the notice is gone once it ended', async () => {
    const user = userEvent.setup()
    grid()
    await user.click(await screen.findByTestId('notice-run-review'))
    await waitFor(() => expect(m.startDesignReview).toHaveBeenCalledTimes(1))
    expect(m.startDesignReview.mock.calls[0].slice(1)).toEqual([9, 'c', 'v1'])
    state = never({ review_running: true })
    await refresh()
    expect(await screen.findByTestId('notice-review-running')).toBeInTheDocument()
    expect(screen.queryByTestId('notice-run-review')).toBeNull()
    expect(screen.getByTestId('approve-all')).toBeDisabled()
    state = never({ reviewed: true })
    await refresh()
    await waitFor(() => expect(screen.queryByTestId('approve-notice')).toBeNull())
    expect(screen.getByTestId('approve-all')).toBeEnabled()
  })

  it('Approve without a review approves the ticked screens', async () => {
    const user = userEvent.setup()
    grid()
    await user.click(await screen.findByTestId('notice-approve-without'))
    await waitFor(() => expect(m.approveScreen).toHaveBeenCalledTimes(2))
    expect(m.approveScreen.mock.calls.map((c) => c[3])).toEqual(['Experiment list', 'Detail'])
  })

  it('shows why the last review did not finish', async () => {
    state = never({ review_error: 'no screenshots to review: Chromium is not installed' })
    grid()
    expect(await screen.findByTestId('notice-review-error')).toHaveTextContent('no screenshots to review: Chromium is not installed')
  })

  it('says nothing for a reviewed option with screenshots', async () => {
    state = never({ reviewed: true })
    grid()
    await screen.findAllByTestId('approve-card')
    expect(screen.queryByTestId('approve-notice')).toBeNull()
  })

  it('does not offer a review while the budget is used up, and says why', async () => {
    grid({ paused: true })
    expect(await screen.findByTestId('notice-run-review')).toBeDisabled()
  })
})

describe('the screenshots', () => {
  it('while they are taken Approve all is off with the reason and turns on by itself', async () => {
    state = noShots('running')
    grid()
    expect(await screen.findByTestId('notice-shots-taking')).toHaveTextContent('Taking the screenshots, about a minute')
    expect(screen.getByTestId('approve-all')).toBeDisabled()
    expect(screen.getByTestId('notice-approve-without')).toBeDisabled()
    expect(screen.getAllByTestId('approve-card').map((c) => c.getAttribute('data-kind'))).toEqual(['no-shot', 'no-shot'])
    expect(screen.queryByTestId('card-approve')).toBeNull() // no card is "to approve" without a screenshot
    state = never()
    await refresh() // no reload
    await waitFor(() => expect(screen.getByTestId('approve-all')).toBeEnabled())
    expect(screen.getAllByTestId('approve-card').map((c) => c.getAttribute('data-kind'))).toEqual(['to-approve', 'to-approve'])
    expect(screen.queryByTestId('notice-shots-taking')).toBeNull()
  })

  it.each([
    ['none', '', 'There are no screenshots yet.'],
    ['failed', 'the browser crashed', 'Taking the screenshots failed: the browser crashed'],
    ['unavailable', 'Chromium is not installed', 'The screenshots are not available: Chromium is not installed'],
  ] as const)('%s: the reason, with Run review and Take screenshots', async (status, error, text) => {
    const user = userEvent.setup()
    state = noShots(status, error)
    grid()
    expect(await screen.findByTestId('notice-shots-missing')).toHaveTextContent(text)
    expect(screen.getByTestId('approve-all')).toBeDisabled()
    await user.click(screen.getByTestId('notice-take-shots'))
    await waitFor(() => expect(m.takeDesignShots).toHaveBeenCalledTimes(1))
    expect(m.takeDesignShots.mock.calls[0].slice(1)).toEqual([9, 'c', 'v1'])
    state = noShots('running')
    await refresh()
    expect(await screen.findByTestId('notice-shots-taking')).toBeInTheDocument()
  })

  it('Run review is offered once when the option was never reviewed and has no screenshots', async () => {
    state = noShots('none')
    grid()
    await screen.findByTestId('notice-shots-missing')
    expect(screen.getAllByTestId('notice-run-review')).toHaveLength(1)
    expect(screen.getByTestId('notice-take-shots')).toBeEnabled()
  })

  it('a review may start while only the screenshots are being taken', async () => {
    state = noShots('running')
    grid()
    expect(await screen.findByTestId('notice-run-review')).toBeEnabled()
  })

  it('Approve without a review turns on when the screenshots are there', async () => {
    state = noShots('running')
    grid()
    expect(await screen.findByTestId('notice-approve-without')).toBeDisabled()
    state = never()
    await refresh()
    await waitFor(() => expect(screen.getByTestId('notice-approve-without')).toBeEnabled())
  })
})

describe('a review that is running', () => {
  it('turns Approve all and the card buttons off with the reason, though "a job is running" is also true', async () => {
    state = never({ review_running: true })
    grid({ editable: false, lockedReason: 'A job is running. Wait for it to finish.' })
    expect(await screen.findByTestId('notice-review-running')).toHaveTextContent('The review is running')
    expect(screen.getByTestId('approve-all')).toBeDisabled()
    expect(screen.getAllByTestId('card-approve').every((b) => (b as HTMLButtonElement).disabled)).toBe(true)
  })
})

describe('an approval that fails', () => {
  const server = (message: string) => m.approveScreen.mockRejectedValue(new Error(message))

  it('Approve all keeps the server message in the line that stays, with both buttons for a missing screenshot', async () => {
    const user = userEvent.setup()
    state = never({ reviewed: true })
    grid()
    await screen.findAllByTestId('approve-card')
    server(MISSING)
    state = noShots('none') // what the list says after the failed approval
    await user.click(screen.getByTestId('approve-all'))
    const line = await screen.findByTestId('approve-progress')
    await waitFor(() => expect(line).toHaveTextContent(`Approved 0 of 2. ${MISSING}.`))
    expect(toast.error).not.toHaveBeenCalled() // the line replaces the toast
    const actions = await screen.findByTestId('approve-fail-actions')
    expect(within(actions).getByTestId('notice-take-shots')).toBeInTheDocument()
    expect(within(actions).getByTestId('notice-run-review')).toBeInTheDocument()
  })

  it('shows the same line for one screen', async () => {
    const user = userEvent.setup()
    state = never({ reviewed: true })
    grid()
    const cards = await screen.findAllByTestId('approve-card')
    server(MISSING)
    state = noShots('none')
    await user.click(within(cards[0]).getByTestId('card-approve'))
    await waitFor(() => expect(screen.getByTestId('approve-progress')).toHaveTextContent(`Approved 0 of 1. ${MISSING}.`))
    expect(await screen.findByTestId('approve-fail-actions')).toBeInTheDocument()
  })

  it('another reason is shown as it is, with no screenshot buttons', async () => {
    const user = userEvent.setup()
    state = never({ reviewed: true })
    grid()
    await screen.findAllByTestId('approve-card')
    server('apply or reject the approved changes for this screen first')
    await user.click(screen.getByTestId('approve-all'))
    await waitFor(() => expect(screen.getByTestId('approve-progress')).toHaveTextContent('Approved 0 of 2. “Experiment list”: apply or reject the approved changes for this screen first.'))
    expect(screen.queryByTestId('approve-fail-actions')).toBeNull()
  })

  it('Take screenshots under the line starts them', async () => {
    const user = userEvent.setup()
    state = never({ reviewed: true })
    grid()
    await screen.findAllByTestId('approve-card')
    server(MISSING)
    state = noShots('failed', 'the browser crashed')
    await user.click(screen.getByTestId('approve-all'))
    const actions = await screen.findByTestId('approve-fail-actions')
    await user.click(within(actions).getByTestId('notice-take-shots'))
    await waitFor(() => expect(m.takeDesignShots).toHaveBeenCalledTimes(1))
  })
})

describe('the Finish popup', () => {
  it('lists the states with no screenshot yet, and does not say all screens are approved', async () => {
    const user = userEvent.setup()
    state = noShots('none')
    wrap(
      <FinishPopup open onOpenChange={() => {}} number={9} option="c" version="v1" gate={gate()} screens={state} pins={[]} state={{ briefApproved: true, openQuestions: 0, busy: false }} onGo={() => {}} onDone={() => {}} />,
    )
    expect(await screen.findByTestId('fix-no-shots')).toHaveTextContent('2 states have no screenshot yet')
    await user.click(screen.getByTestId('finish-recommended'))
    expect(screen.getByTestId('recommended-still')).toHaveTextContent('2 states with no screenshot yet')
    expect(screen.getByTestId('recommended-list')).not.toHaveTextContent('All screens are approved already')
  })

  it('shows the server message when an approval fails', async () => {
    const user = userEvent.setup()
    state = never({ reviewed: true })
    m.approveScreen.mockRejectedValue(new Error(MISSING))
    wrap(
      <FinishPopup open onOpenChange={() => {}} number={9} option="c" version="v1" gate={gate()} screens={state} pins={[]} state={{ briefApproved: true, openQuestions: 0, busy: false }} onGo={() => {}} onDone={() => {}} />,
    )
    await user.click(await screen.findByTestId('fix-approve-screens'))
    expect(await screen.findByTestId('fix-approve-failed')).toHaveTextContent(`Approved 0 of 2. ${MISSING}.`)
  })
})
