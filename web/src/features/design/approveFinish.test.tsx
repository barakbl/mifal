import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api, HttpError } from '@/lib/api/client'
import type { FinishGate, Pin, ScreenStatus, ScreensState } from '@/lib/api/types'
import { ApproveGrid } from './ApproveGrid'
import { FinishPopup } from './FinishPopup'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getScreens: vi.fn(), getFinishGate: vi.fn(), approveScreen: vi.fn(), undoDrop: vi.fn(), applyDesignChanges: vi.fn(), reopenScreen: vi.fn(), setShotOverride: vi.fn(), clearShotOverride: vi.fn(), decideFindings: vi.fn(), decideFinding: vi.fn(), getBrief: vi.fn(), patchPin: vi.fn() } }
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

  describe('a screen with open changes', () => {
    const pin = (id: string, text: string): Pin => ({ id, selector: '#x', rx: 0.5, ry: 0.5, text, status: 'proposed', reason: '', created_at: '2026-01-01T00:00:00Z', source: 'ui', screen: 'Board' } as Pin)
    const open = () => {
      screens = { ...screens, screens: screens.screens.map((x) => (x.screen === 'Board' ? { ...x, open_items: 2, status: 'has open items' as const } : x)) }
    }

    it('lists the changes, with Reject and Show, and starts unticked for Approve all', async () => {
      open()
      const onShow = vi.fn()
      m.decideFinding.mockResolvedValue({})
      const user = userEvent.setup()
      grid({ pins: [pin('p1', 'Make the heading bigger'), pin('p2', 'Tighten the spacing')], onShow })
      const cards = await screen.findAllByTestId('approve-card')
      expect(within(cards[0]).getByTestId('card-open-changes')).toHaveTextContent('2 open changes')
      expect(within(cards[0]).getAllByTestId('card-change')).toHaveLength(2)
      expect(within(cards[0]).getByTestId('card-tick')).not.toBeChecked()
      expect(screen.getByTestId('approve-all')).toHaveTextContent('1 ticked')
      await user.click(within(cards[0]).getAllByTestId('card-change-show')[1])
      expect(onShow).toHaveBeenCalledWith(expect.objectContaining({ id: 'p2' }))
      await user.click(within(cards[0]).getAllByTestId('card-change-reject')[0])
      expect(within(cards[0]).getByTestId('card-change-reject-confirm')).toBeDisabled()
      await user.type(within(cards[0]).getByTestId('card-change-reason'), 'Not for this release')
      await user.click(within(cards[0]).getByTestId('card-change-reject-confirm'))
      await waitFor(() => expect(m.decideFinding).toHaveBeenCalled())
      expect(m.decideFinding.mock.calls[0].slice(4)).toEqual(['p1', { action: 'reject', reason: 'Not for this release' }])
    })

    const pinsOf = () => [
      { ...pin('p1', 'Make the heading bigger'), source: 'ui' as const },
      { ...pin('p2', 'Use the real names'), source: 'you' as const, status: 'approved' as const },
    ]

    it('Approve anyway lists every change, the owner own first, and sends exactly those ids on Drop', async () => {
      open()
      const user = userEvent.setup()
      grid({ pins: pinsOf() })
      const cards = await screen.findAllByTestId('approve-card')
      expect(within(cards[0]).queryByTestId('card-approve')).toBeNull()
      await user.click(within(cards[0]).getByTestId('card-approve-anyway'))
      const changes = await screen.findAllByTestId('drop-change')
      expect(changes.map((c) => within(c).getByTestId('drop-source').textContent)).toEqual(['Asked by You', 'Asked by UI review'])
      expect(within(changes[0]).getByTestId('drop-approved')).toBeInTheDocument()
      expect(screen.getByTestId('drop-confirm')).toHaveTextContent('Approve and drop 2 changes')
      expect(m.approveScreen).not.toHaveBeenCalled()
      await user.click(screen.getByTestId('drop-confirm'))
      await waitFor(() => expect(m.approveScreen).toHaveBeenCalledTimes(1))
      const [screenName, extra] = m.approveScreen.mock.calls[0].slice(3)
      expect(screenName).toBe('Board')
      expect(extra).toEqual({ drop: ['p2', 'p1'], batch: expect.any(String) })
    })

    it('Carry to dev sends the same ids as carry', async () => {
      open()
      const user = userEvent.setup()
      grid({ pins: pinsOf() })
      await user.click(within((await screen.findAllByTestId('approve-card'))[0]).getByTestId('card-approve-anyway'))
      await user.click(await screen.findByTestId('drop-carry'))
      await waitFor(() => expect(m.approveScreen).toHaveBeenCalledTimes(1))
      expect(m.approveScreen.mock.calls[0][4]).toEqual({ carry: ['p2', 'p1'], batch: expect.any(String) })
    })

    it('cancel approves nothing, and a list that does not match the count cannot be confirmed', async () => {
      open()
      const user = userEvent.setup()
      grid({ pins: [pin('p1', 'Make the heading bigger')] }) // the server counts 2
      await user.click(within((await screen.findAllByTestId('approve-card'))[0]).getByTestId('card-approve-anyway'))
      expect(await screen.findByTestId('drop-confirm')).toBeDisabled()
      await user.click(screen.getByTestId('drop-cancel'))
      expect(screen.queryByTestId('drop-dialog')).toBeNull()
      expect(m.approveScreen).not.toHaveBeenCalled()
    })

    it('loads the changes again when the server counts more than the list shows', async () => {
      open()
      const user = userEvent.setup()
      grid({ pins: [pin('p1', 'Make the heading bigger')] }) // the server counts 2
      await screen.findAllByTestId('approve-card')
      const before = m.getScreens.mock.calls.length
      await user.click(within((await screen.findAllByTestId('approve-card'))[0]).getByTestId('card-approve-anyway'))
      await screen.findByTestId('drop-dialog')
      await waitFor(() => expect(m.getScreens.mock.calls.length).toBeGreaterThan(before))
    })

    it('says the list changed when the server refuses it, and stays open', async () => {
      open()
      m.approveScreen.mockRejectedValueOnce(new HttpError(409, 'the open changes of this screen changed', { reason: 'open_changes_changed' }))
      const user = userEvent.setup()
      grid({ pins: pinsOf() })
      await user.click(within((await screen.findAllByTestId('approve-card'))[0]).getByTestId('card-approve-anyway'))
      await user.click(await screen.findByTestId('drop-confirm'))
      expect(await screen.findByTestId('drop-moved')).toHaveTextContent('The list changed. Look again.')
      expect(screen.getByTestId('drop-dialog')).toBeInTheDocument()
    })

    it('Approve all asks first for a ticked screen with changes, and approves the clean one with no list', async () => {
      open()
      const user = userEvent.setup()
      grid({ pins: pinsOf() })
      const cards = await screen.findAllByTestId('approve-card')
      await user.click(within(cards[0]).getByTestId('card-tick'))
      await user.click(screen.getByTestId('approve-all'))
      await user.click(await screen.findByTestId('drop-confirm'))
      await waitFor(() => expect(m.approveScreen).toHaveBeenCalledTimes(2))
      const byScreen = Object.fromEntries(m.approveScreen.mock.calls.map((c) => [c[3], c[4]]))
      expect(byScreen['Save dialog']).toEqual(undefined)
      expect(byScreen.Board).toEqual({ drop: ['p2', 'p1'], batch: expect.any(String) })
    })
  })

  describe('a screen with approved changes that are not applied yet', () => {
    const waiting = () => {
      screens = { ...screens, screens: screens.screens.map((x) => (x.screen === 'Board' ? { ...x, open_items: 3, approved_items: 3, status: 'has open items' as const } : x)) }
    }

    it('offers Apply first, leaves the screen out of Approve all and disables its tick', async () => {
      waiting()
      m.applyDesignChanges.mockResolvedValue({})
      const user = userEvent.setup()
      grid()
      const cards = await screen.findAllByTestId('approve-card')
      expect(screen.getByTestId('apply-first')).toHaveTextContent('3 changes you approved are not in the demo yet. Apply them first.')
      expect(screen.getByTestId('apply-first-button')).toHaveTextContent('Apply 3 changes')
      expect(within(cards[0]).getByTestId('card-tick')).toBeDisabled()
      expect(screen.getByTestId('approve-all')).toHaveTextContent('1 ticked')
      await user.click(screen.getByTestId('apply-first-button'))
      await waitFor(() => expect(m.applyDesignChanges).toHaveBeenCalled())
      expect(m.applyDesignChanges.mock.calls[0].slice(3)).toEqual([{ version: 'v2' }])
    })

    it('asks to reopen the approved screens when Apply is refused, and then sends them in reopen', async () => {
      waiting()
      m.applyDesignChanges.mockRejectedValueOnce(new HttpError(409, 'p1 is about Board, which is approved: reopen the screen first', { reason: 'screen_frozen', screens: ['Board', 'Save dialog'] }))
      m.applyDesignChanges.mockResolvedValue({})
      const onRefine = vi.fn()
      const user = userEvent.setup()
      grid({ onRefine })
      await user.click(await screen.findByTestId('apply-first-button'))
      expect(await screen.findByTestId('reopen-apply')).toHaveTextContent('These changes are about 2 approved screens. Reopen them and apply?')
      expect(screen.getByTestId('reopen-apply-screens')).toHaveTextContent('BoardSave dialog')
      await user.click(screen.getByTestId('reopen-apply-confirm'))
      await waitFor(() => expect(m.applyDesignChanges).toHaveBeenCalledTimes(2))
      expect(m.applyDesignChanges.mock.calls[1].slice(3)).toEqual([{ version: 'v2', reopen: ['Board', 'Save dialog'] }])
      await waitFor(() => expect(onRefine).toHaveBeenCalled())
    })

    it('Cancel on the reopen question sends nothing more', async () => {
      waiting()
      m.applyDesignChanges.mockRejectedValueOnce(new HttpError(409, 'p1 is about Board, which is approved: reopen the screen first', { reason: 'screen_frozen', screens: ['Board', 'Save dialog'] }))
      const user = userEvent.setup()
      grid()
      await user.click(await screen.findByTestId('apply-first-button'))
      await user.click(await screen.findByTestId('reopen-apply-cancel'))
      await waitFor(() => expect(screen.queryByTestId('reopen-apply')).not.toBeInTheDocument())
      expect(m.applyDesignChanges).toHaveBeenCalledTimes(1)
    })

    it('shows the dropped line with Undo, and Undo sends the batch', async () => {
      screens = { ...screens, dropped: { batch: 'b7', count: 5, screens: ['Board'] } }
      m.undoDrop.mockResolvedValue({ ...screens, dropped: null })
      const user = userEvent.setup()
      grid()
      expect(await screen.findByTestId('dropped-line')).toHaveTextContent('5 changes were dropped')
      await user.click(screen.getByTestId('dropped-undo'))
      await waitFor(() => expect(m.undoDrop).toHaveBeenCalled())
      expect(m.undoDrop.mock.calls[0].slice(3)).toEqual(['b7'])
    })
  })

  it('shows only the filter that a link asked for', async () => {
    grid({ filterRequest: { filter: 'no-shot', nonce: 1 } })
    await screen.findAllByTestId('approve-card')
    expect(screen.getAllByTestId('approve-card')).toHaveLength(1)
    expect(screen.getByTestId('filter-no-shot')).toHaveAttribute('aria-pressed', 'true')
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

describe('open changes that are not on a known screen', () => {
  const lost = (id: string, over: Partial<Pin> = {}): Pin => ({
    id, selector: '#x', rx: 0.5, ry: 0.5, text: `lost ${id}`, status: 'proposed', reason: '', created_at: '2026-01-01T00:00:00Z', source: 'ux',
    screen: 'experiment-runing', screen_unknown: true, ...over,
  } as Pin)

  it('are listed above the cards with the written name, even when every screen is approved, and take a chosen screen', async () => {
    const user = userEvent.setup()
    screens = { version: 'v2', screens: [scr('Board', { status: 'approved' }), scr('Save dialog', { status: 'approved' })] }
    m.getFinishGate.mockResolvedValue(gate())
    m.patchPin.mockResolvedValue({})
    grid({ pins: [lost('p1'), lost('p2', { status: 'rejected' }), lost('p3', { screen_unknown: false, screen: 'Board' })] })
    const box = await screen.findByTestId('unknown-screen-changes')
    expect(box).toHaveTextContent('1 open change is not on a known screen')
    expect(within(box).getAllByTestId('unknown-change')).toHaveLength(1)
    expect(box).toHaveTextContent('Written as “experiment-runing”')
    expect(screen.getByTestId('approve-count')).toHaveTextContent('2 of 2 screens approved')
    const choose = screen.getByTestId('unknown-choose-p1') as HTMLSelectElement
    expect([...choose.options].map((o) => o.text)).toEqual(['Choose the screen…', 'Board', 'Save dialog'])
    await user.selectOptions(choose, 'Save dialog')
    await waitFor(() => expect(m.patchPin).toHaveBeenCalledWith('test', 9, 'a', 'v2', 'p1', { screen: 'Save dialog' }))
  })

  it('are not shown when there are none, and cannot be assigned while the design is locked', async () => {
    grid({ pins: [] })
    await screen.findAllByTestId('approve-card')
    expect(screen.queryByTestId('unknown-screen-changes')).toBeNull()
  })

  it('a locked design shows them without a choice', async () => {
    grid({ pins: [lost('p1')], editable: false, lockedReason: 'A job is running' })
    expect(await screen.findByTestId('unknown-screen-changes')).toBeInTheDocument()
    expect(screen.queryByTestId('unknown-choose-p1')).toBeNull()
  })

  it('are counted in the Finish popup, which never blocks on them by itself', async () => {
    wrap(
      <FinishPopup open onOpenChange={() => {}} number={9} option="a" version="v2" gate={gate()} screens={screens} pins={[lost('p1'), lost('p2')]} state={{ briefApproved: true, openQuestions: 0, busy: false }} onGo={() => {}} onDone={() => {}} />,
    )
    expect(await screen.findByTestId('fix-unknown-screen')).toHaveTextContent('2 changes are not on a known screen')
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

  it('names Apply first and leaves a screen with approved changes out of the recommended choices', async () => {
    screens = { ...screens, screens: screens.screens.map((x) => (x.screen === 'Board' ? { ...x, open_items: 2, approved_items: 2 } : x)), dropped: { batch: 'b1', count: 4, screens: ['Save dialog'] } }
    const user = userEvent.setup()
    popup(gate())
    expect(await screen.findByTestId('fix-apply')).toHaveTextContent('2 changes you approved are not in the demo yet')
    expect(screen.getByTestId('fix-screens')).toHaveTextContent('2 screens to approve')
    expect(screen.getByTestId('dropped-line')).toHaveTextContent('4 changes were dropped')
    await user.click(screen.getByTestId('finish-recommended'))
    expect(screen.getByTestId('recommended-list')).toHaveTextContent('Approve 2 screens: Save dialog, Saved searches')
    expect(screen.getByTestId('recommended-still')).toHaveTextContent('2 approved changes to apply')
    await user.click(screen.getByTestId('finish-recommended-go'))
    await waitFor(() => expect(m.approveScreen).toHaveBeenCalledTimes(2))
    expect(m.approveScreen.mock.calls.map((c) => c[3])).toEqual(['Save dialog', 'Saved searches'])
    expect(m.approveScreen.mock.calls.every((c) => c[4] === undefined)).toBe(true)
  })

  it('asks to reopen the approved screens when its Apply is refused, and then sends them in reopen', async () => {
    screens = { ...screens, screens: screens.screens.map((x) => (x.screen === 'Board' ? { ...x, open_items: 2, approved_items: 2 } : x)) }
    m.applyDesignChanges.mockRejectedValueOnce(new HttpError(409, 'p1 is about Board, which is approved: reopen the screen first', { reason: 'screen_frozen', screens: ['Board', 'Save dialog'] }))
    m.applyDesignChanges.mockResolvedValue({})
    const user = userEvent.setup()
    popup(gate())
    await user.click(await within(await screen.findByTestId('fix-apply')).findByTestId('apply-first-button'))
    expect(await screen.findByTestId('reopen-apply')).toHaveTextContent('These changes are about 2 approved screens. Reopen them and apply?')
    await user.click(screen.getByTestId('reopen-apply-confirm'))
    await waitFor(() => expect(m.applyDesignChanges).toHaveBeenCalledTimes(2))
    expect(m.applyDesignChanges.mock.calls[1].slice(3)).toEqual([{ version: 'v2', reopen: ['Board', 'Save dialog'] }])
    expect(screen.getByTestId('finish-popup')).toBeInTheDocument()
  })

  it('goes straight to the split when nothing is missing', async () => {
    popup(gate({ can_finish: true }))
    expect(await screen.findByTestId('split-stub')).toBeInTheDocument()
  })
})
