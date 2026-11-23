import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { UpdateState } from '@/lib/api/types'
import { bannerModel, UpdateBanner } from './update-banner'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getUpdate: vi.fn(), applyUpdate: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const base: UpdateState = {
  status: 'available', mode: 'notify', reason: null, blocker: null, command: null, behind: 2,
  commits: [{ sha: 'abc1234', subject: 'Add the thing' }, { sha: 'def5678', subject: 'Fix the bug' }],
  current: 'aaa', target: 'bbb', needs_restart: true, needs_reload: false, running: 0, step: null, error: null,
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

  it('shows why an update is blocked and the command to run by hand', async () => {
    show({ ...base, status: 'blocked', reason: 'tracked files have uncommitted changes', command: 'cd server && uv sync' })
    expect(await screen.findByTestId('update-detail')).toHaveTextContent('tracked files have uncommitted changes')
    expect(screen.getByText('cd server && uv sync')).toBeInTheDocument()
    expect(screen.queryByTestId('update-apply')).toBeNull()
  })

  it('says it waits for running runs and offers Update now', async () => {
    m.applyUpdate.mockResolvedValue({ ...base, status: 'applying' })
    show({ ...base, status: 'waiting', running: 3 })
    expect(await screen.findByTestId('update-title')).toHaveTextContent('update waits for 3 running runs')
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
