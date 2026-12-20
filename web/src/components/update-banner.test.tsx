import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { UpdateState } from '@/lib/api/types'
import { bannerModel, restartTiming, UpdateBanner } from './update-banner'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getUpdate: vi.fn(), applyUpdate: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const base: UpdateState = {
  status: 'available', mode: 'notify', reason: null, blocker: null, command: null, behind: 2,
  commits: [{ sha: 'abc1234', subject: 'Add the thing' }, { sha: 'def5678', subject: 'Fix the bug' }],
  current: 'aaa', target: 'bbb', needs_restart: true, needs_reload: false, running: 0, merging: 0, step: null, error: null, boot_id: 'boot-1',
}

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
})

const show = (s: UpdateState) => {
  m.getUpdate.mockResolvedValue(s)
  return renderApp(<UpdateBanner />)
}

describe('bannerModel', () => {
  it('names a running merge stage next to the runs', () => {
    expect(bannerModel({ ...base, status: 'waiting', running: 1, merging: 1 })?.title).toBe('update waits for 1 running step and 1 PR merge')
    expect(bannerModel({ ...base, status: 'waiting', running: 0, merging: 2 })?.title).toBe('update waits for 2 PR merges')
  })

  it('shows nothing when up to date, unavailable, or a done update that needs no reload', () => {
    for (const status of ['up_to_date', 'unavailable'] as const) expect(bannerModel({ ...base, status })).toBeNull()
    expect(bannerModel({ ...base, status: 'done' })).toBeNull()
    expect(bannerModel({ ...base, status: 'done', needs_reload: true })?.detail).toMatch(/Reload/)
  })
})

describe('UpdateBanner', () => {
  it('announces the update with its commits and applies it', async () => {
    m.applyUpdate.mockResolvedValue({ ...base, status: 'applying', step: 'pausing runs' })
    show(base)
    expect(await screen.findByTestId('update-title')).toHaveTextContent('mifal update available: 2 commits')
    await userEvent.click(screen.getByTestId('update-toggle'))
    expect(screen.getByTestId('update-commits')).toHaveTextContent('Add the thing')
    expect(screen.getByTestId('update-apply')).toHaveTextContent('Update & restart')
    await userEvent.click(screen.getByTestId('update-apply'))
    await waitFor(() => expect(m.applyUpdate).toHaveBeenCalledWith(false))
  })

  it('publishes its height for pages that fill the window, and clears it when it goes', async () => {
    const height = vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockReturnValue(45)
    const view = show(base)
    await screen.findByTestId('update-banner')
    expect(document.documentElement.style.getPropertyValue('--banner-h')).toBe('45px')
    view.unmount()
    expect(document.documentElement.style.getPropertyValue('--banner-h')).toBe('')
    height.mockRestore()
  })

  it('shows why an update is blocked and the command to run by hand', async () => {
    show({ ...base, status: 'blocked', reason: 'tracked files have uncommitted changes', command: 'cd server && uv sync' })
    expect(await screen.findByTestId('update-detail')).toHaveTextContent('tracked files have uncommitted changes')
    expect(screen.getByText('cd server && uv sync')).toBeInTheDocument()
    expect(screen.queryByTestId('update-apply')).toBeNull()
  })

  it('says it waits for running steps and offers Update now', async () => {
    m.applyUpdate.mockResolvedValue({ ...base, status: 'applying' })
    show({ ...base, status: 'waiting', running: 3 })
    expect(await screen.findByTestId('update-title')).toHaveTextContent('update waits for 3 running steps')
    expect(screen.getByText('Runs pause at their next step and continue after the restart.')).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('update-now'))
    await waitFor(() => expect(m.applyUpdate).toHaveBeenCalledWith(true))
  })

  it('prompts to reload after a web-only update', async () => {
    show({ ...base, status: 'done', needs_reload: true, needs_restart: false })
    expect(await screen.findByTestId('update-reload')).toBeInTheDocument()
  })

  it('shows a failure with its error and a retry', async () => {
    show({ ...base, status: 'failed', error: 'the build failed' })
    expect(await screen.findByTestId('update-detail')).toHaveTextContent('the build failed')
    expect(screen.getByTestId('update-retry')).toBeInTheDocument()
  })

  it('renders nothing when up to date', async () => {
    show({ ...base, status: 'up_to_date', behind: 0, commits: [] })
    await waitFor(() => expect(m.getUpdate).toHaveBeenCalled())
    expect(screen.queryByTestId('update-banner')).toBeNull()
  })
})

describe('UpdateBanner restart', () => {
  const reload = vi.fn()
  beforeEach(() => {
    vi.stubGlobal('location', { ...window.location, reload })
    reload.mockReset()
  })
  afterEach(() => { restartTiming.timeoutMs = 60_000; restartTiming.pollMs = 1000; vi.unstubAllGlobals() })

  it('reloads by itself when the server comes back with a new boot_id', async () => {
    m.getUpdate
      .mockResolvedValueOnce({ ...base, status: 'applying', step: 'restarting' })
      .mockRejectedValueOnce(new Error('down'))
      .mockResolvedValue({ ...base, status: 'up_to_date', boot_id: 'boot-2' })
    restartTiming.pollMs = 50
    renderApp(<UpdateBanner />)
    expect(await screen.findByTestId('update-title')).toHaveTextContent('restarting')
    await waitFor(() => expect(reload).toHaveBeenCalled(), { timeout: 5000 })
  })

  it('falls back to a manual Reload when the server does not come back', async () => {
    m.getUpdate.mockResolvedValue({ ...base, status: 'applying', step: 'restarting' })
    restartTiming.timeoutMs = 50
    renderApp(<UpdateBanner />)
    expect(await screen.findByTestId('update-reload')).toBeInTheDocument()
    expect(reload).not.toHaveBeenCalled()
  })
})
