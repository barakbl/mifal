import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { FinishGate, ScreenStatus, ScreensState } from '@/lib/api/types'
import { ApproveGrid } from './ApproveGrid'
import { FinishPopup } from './FinishPopup'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getScreens: vi.fn(), getFinishGate: vi.fn(), approveScreen: vi.fn(), reopenScreen: vi.fn(), setShotOverride: vi.fn(), clearShotOverride: vi.fn(), decideFindings: vi.fn(), getBrief: vi.fn() } }
})
vi.mock('sonner', () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn(), info: vi.fn() }) }))
vi.mock('./FinishDialog', () => ({ FinishDialog: ({ open }: { open: boolean }) => (open ? <div data-testid="split-stub" /> : null) }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const scr = (screen: string, p: Partial<ScreenStatus> = {}): ScreenStatus => ({
  screen, status: 'not reviewed', reason: '', version: 'v2', open_items: 0,
  states: [{ state: 'default', file: `${screen}.png`, reached: true, override: '' }], ...p,
})
const gate = (p: Partial<FinishGate> = {}): FinishGate => ({ can_finish: false, review_version: 'v2', blockers: [], ...p })
let screens: ScreensState

function wrap(ui: React.ReactNode) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={['/r/test']}><Routes><Route path="/r/:repo" element={ui} /></Routes></MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  screens = { version: 'v2', screens: [scr('Board'), scr('Save dialog', { reason: 'changed by v2: new layout' }), scr('Saved searches', { states: [{ state: 'error', file: '', reached: false, override: '' }] }), scr('Print view', { status: 'not needed', reason: 'Covered by Board' })] }
  m.getScreens.mockImplementation(async () => screens)
  m.getFinishGate.mockResolvedValue(gate({ missing_shots: [{ screen: 'Saved searches', state: 'error', why: 'The state was not reached' }] }))
  m.approveScreen.mockImplementation(async (_r: string, _n: number, _o: string, screen: string) => {
    screens = { ...screens, screens: screens.screens.map((s) => (s.screen === screen ? { ...s, status: 'approved' as const } : s)) }
    return screens
  })
  m.setShotOverride.mockResolvedValue({})
})

const grid = (p: Partial<Parameters<typeof ApproveGrid>[0]> = {}) => wrap(<ApproveGrid number={9} option="a" version="v2" editable lockedReason={null} {...p} />)

describe('ApproveGrid', () => {
  it('shows a card per screen with the reopened, no screenshot and not needed states', async () => {
    grid()
    const cards = await screen.findAllByTestId('approve-card')
    expect(cards.map((c) => c.getAttribute('data-kind'))).toEqual(['to-approve', 'reopened', 'no-shot', 'not-needed'])
    expect(within(cards[1]).getByTestId('badge-reopened')).toHaveTextContent('Reopened by v2')
    expect(within(cards[2]).getByTestId('badge-noshot')).toBeInTheDocument()
    expect(within(cards[3]).getByTestId('card-reason')).toHaveTextContent('Covered by Board')
  })

  it('approves every ticked screen once, in order, and skips an unticked one', async () => {
    const user = userEvent.setup()
    grid()
    await screen.findAllByTestId('approve-card')
    expect(screen.getByTestId('approve-all')).toHaveTextContent('2 ticked')
    await user.click(screen.getAllByTestId('card-tick')[1])
    await user.click(screen.getByTestId('approve-all'))
    await waitFor(() => expect(m.approveScreen).toHaveBeenCalledTimes(1))
    expect(m.approveScreen.mock.calls[0][3]).toBe('Board')
  })

  it('filters the cards', async () => {
    const user = userEvent.setup()
    grid()
    await screen.findAllByTestId('approve-card')
    await user.click(screen.getByTestId('filter-reopened'))
    expect(screen.getAllByTestId('approve-card')).toHaveLength(1)
    await user.click(screen.getByTestId('filter-not-needed'))
    expect(screen.getByTestId('card-reason')).toBeInTheDocument()
  })

  it('overrides a state that was not reached only with a reason', async () => {
    const user = userEvent.setup()
    grid()
    await screen.findAllByTestId('approve-card')
    expect(screen.getByTestId('card-override')).toBeDisabled()
    await user.type(screen.getByTestId('card-override-reason'), 'Only reachable with a server error')
    await user.click(screen.getByTestId('card-override'))
    await waitFor(() => expect(m.setShotOverride).toHaveBeenCalled())
    expect(m.setShotOverride.mock.calls[0][3]).toEqual({ screen: 'Saved searches', state: 'error', reason: 'Only reachable with a server error' })
  })

  it('turns Approve all off while a job runs', async () => {
    grid({ editable: false, lockedReason: 'A job is running. Wait for it to finish.' })
    expect(await screen.findByTestId('approve-all')).toBeDisabled()
  })

  it('has an empty state', async () => {
    screens = { version: 'v2', screens: [] }
    grid()
    expect(await screen.findByTestId('approve-empty')).toHaveTextContent('Screens appear once a demo is built')
  })
})

describe('FinishPopup', () => {
  const popup = (g: FinishGate | undefined, state = { briefApproved: true, openQuestions: 0, busy: false }) => wrap(
    <FinishPopup open onOpenChange={() => {}} number={9} option="a" version="v2" gate={g} screens={screens} pins={[]} state={state} onGo={() => {}} onDone={() => {}} />,
  )

  it('lists only what is missing, with inline fixes', async () => {
    popup(gate({ missing_shots: [{ screen: 'Saved searches', state: 'error', why: 'x' }] }))
    expect(await screen.findByTestId('fix-screens')).toHaveTextContent('2 screens to approve')
    expect(screen.getByTestId('fix-shots')).toBeInTheDocument()
    expect(screen.queryByTestId('fix-job')).not.toBeInTheDocument()
    expect(screen.queryByTestId('fix-questions')).not.toBeInTheDocument()
  })

  it('blocks Finish while a job runs and says so', async () => {
    popup(gate(), { briefApproved: true, openQuestions: 0, busy: true })
    expect(await screen.findByTestId('fix-job')).toHaveTextContent('You can finish when it ends')
    expect(screen.getByTestId('finish-recommended')).toBeDisabled()
  })

  it('the recommended choices approve the screens, then open the split', async () => {
    const user = userEvent.setup()
    popup(gate())
    await user.click(await screen.findByTestId('finish-recommended'))
    expect(screen.getByTestId('recommended-list')).toHaveTextContent('Approve 3 screens')
    await user.click(screen.getByTestId('finish-recommended-go'))
    expect(await screen.findByTestId('split-stub')).toBeInTheDocument()
    expect(m.approveScreen).toHaveBeenCalledTimes(3)
  })

  it('goes straight to the split when nothing is missing', async () => {
    popup(gate({ can_finish: true }))
    expect(await screen.findByTestId('split-stub')).toBeInTheDocument()
  })
})
