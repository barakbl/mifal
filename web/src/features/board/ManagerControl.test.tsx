import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import { toast } from 'sonner'
import { api, qk } from '@/lib/api/client'
import type { ManagerEvent } from '@/lib/api/types'
import { ManagerControl, latestUndoable, managerStatusText } from './ManagerControl'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: { getManagerStatus: vi.fn(), setManagerPaused: vi.fn(), listManagerEvents: vi.fn(), undoManagerEvent: vi.fn() },
  }
})
vi.mock('sonner', () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const NOW = Date.parse('2026-12-05T12:00:00Z')
const event = (over: Partial<Omit<ManagerEvent, 'data'>> & { data?: Partial<ManagerEvent['data']> } = {}): ManagerEvent => ({
  id: 5, at: '2026-12-05T11:00:00Z', kind: 'action', problem_key: 'k', ticket: 7, text: 'Manager did: Resume the run. Resumed #7.', link: '',
  ...over,
  data: { auto: true, undo: { undoable: true }, ...over.data },
})

function renderControl() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return { qc, ...render(
    <QueryClientProvider client={qc}>
      <TooltipProvider>
        <MemoryRouter initialEntries={['/r/widgets']}>
          <Routes><Route path="/r/:repo" element={<ManagerControl />} /></Routes>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  ) }
}

beforeEach(() => {
  vi.resetAllMocks()
  m.listManagerEvents.mockResolvedValue([])
})

describe('latestUndoable', () => {
  it('takes the newest automatic undoable action that is not undone and not older than a day', () => {
    const old = event({ id: 1, at: '2026-12-03T11:00:00Z' })
    const done = event({ id: 2, data: { undone: 9 } })
    const manual = event({ id: 3, data: { auto: false } })
    const final = event({ id: 4, data: { undo: { undoable: false, why: 'x' } } })
    expect(latestUndoable([final, manual, done, old], NOW)).toBeNull()
    expect(latestUndoable([final, event({ id: 6 }), old], NOW)?.id).toBe(6)
  })
})

describe('managerStatusText', () => {
  it('names only what is true', () => {
    expect(managerStatusText(false, 0)).toBe('Manager: on')
    expect(managerStatusText(true, 0)).toBe('Manager: on · paused')
    expect(managerStatusText(false, 3)).toBe('Manager: on · 3 waiting')
    expect(managerStatusText(true, 1)).toBe('Manager: on · paused · 1 waiting')
  })
})

describe('ManagerControl', () => {
  it('shows a status chip that links to the activity log', async () => {
    m.getManagerStatus.mockResolvedValue({ enabled: true, paused: true, waiting: 2 })
    renderControl()
    const chip = await screen.findByTestId('manager-status')
    expect(chip).toHaveTextContent('Manager: on · paused · 2 waiting')
    expect(chip).toHaveAttribute('href', '/r/widgets/settings#manager')
  })

  it('has no status chip while the manager is off', async () => {
    m.getManagerStatus.mockResolvedValue({ enabled: false, paused: false, waiting: 0 })
    renderControl()
    await waitFor(() => expect(m.getManagerStatus).toHaveBeenCalled())
    expect(screen.queryByTestId('manager-status')).toBeNull()
  })

  it('shows nothing while the manager is off', async () => {
    m.getManagerStatus.mockResolvedValue({ enabled: false, paused: false, waiting: 0 })
    const { container } = renderControl()
    await waitFor(() => expect(m.getManagerStatus).toHaveBeenCalled())
    expect(container).toBeEmptyDOMElement()
  })

  it('pauses the manager and shows it paused', async () => {
    m.getManagerStatus.mockResolvedValue({ enabled: true, paused: false, waiting: 0 })
    m.setManagerPaused.mockResolvedValue({ enabled: true, paused: true, waiting: 0 })
    renderControl()
    const button = await screen.findByTestId('manager-pause')
    expect(button).toHaveAttribute('aria-pressed', 'false')
    await userEvent.click(button)
    expect(m.setManagerPaused).toHaveBeenCalledWith('widgets', true)
    await waitFor(() => expect(screen.getByTestId('manager-pause')).toHaveAttribute('aria-pressed', 'true'))
    expect(screen.getByTestId('manager-pause')).toHaveAccessibleName('Resume the manager')
  })

  it('offers Undo for the managers last automatic action', async () => {
    m.getManagerStatus.mockResolvedValue({ enabled: true, paused: false, waiting: 0 })
    m.listManagerEvents.mockResolvedValue([event({ at: new Date().toISOString() })])
    m.undoManagerEvent.mockResolvedValue({ ok: true, message: 'Cancelled run 2 of #7.' })
    renderControl()
    const undo = await screen.findByTestId('manager-undo')
    expect(undo).toHaveAccessibleName(/Undo: Manager did: Resume the run/)
    await userEvent.click(undo)
    expect(m.undoManagerEvent).toHaveBeenCalledWith('widgets', 5)
  })

  it('says what the manager did in a toast with Undo when a new automatic action arrives', async () => {
    m.getManagerStatus.mockResolvedValue({ enabled: true, paused: false, waiting: 0 })
    m.listManagerEvents.mockResolvedValue([event({ id: 4, at: new Date().toISOString() })])
    const { qc } = renderControl()
    await screen.findByTestId('manager-undo')
    expect(toast).not.toHaveBeenCalled() // what was there at load is not news
    act(() => qc.setQueryData(qk.managerEvents('widgets'), [event({ id: 8, at: new Date().toISOString() }), event({ id: 4, at: new Date().toISOString() })]))
    await waitFor(() => expect(toast).toHaveBeenCalledTimes(1))
    expect(toast).toHaveBeenCalledWith(expect.stringMatching(/Manager did/), expect.objectContaining({ action: expect.objectContaining({ label: 'Undo' }) }))
  })
})
