import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { UpdateState } from '@/lib/api/types'
import { canRestartNow, RestartButton } from './restart-button'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getUpdate: vi.fn(), applyUpdate: vi.fn(), listRepos: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const base: UpdateState = {
  status: 'up_to_date', mode: 'notify', reason: null, blocker: null, command: null, behind: 0, commits: [],
  current: 'aaa', target: null, needs_restart: false, needs_reload: false, running: 0, merging: 0, step: null, error: null, boot_id: 'b1',
}

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue({ repos: [], last_repo: null, running_total: 2, max_concurrent_total: 5 })
})

describe('canRestartNow', () => {
  it('is true only when self-update works and nothing is being applied', () => {
    for (const status of ['up_to_date', 'available', 'done', 'failed'] as const) expect(canRestartNow({ ...base, status })).toBe(true)
    for (const status of ['unavailable', 'blocked', 'waiting', 'applying'] as const) expect(canRestartNow({ ...base, status })).toBe(false)
    expect(canRestartNow(undefined)).toBe(false)
  })
})

describe('RestartButton', () => {
  it('confirms with the running count, then asks for a restart', async () => {
    m.getUpdate.mockResolvedValue(base)
    m.applyUpdate.mockResolvedValue({ ...base, status: 'applying', step: 'pausing runs' })
    renderApp(<RestartButton />)
    const btn = await screen.findByTestId('restart-now')
    await waitFor(() => expect(btn).toBeEnabled())
    await waitFor(() => expect(m.listRepos).toHaveBeenCalled())
    await userEvent.click(btn)
    expect(await screen.findByTestId('restart-dialog-text')).toHaveTextContent('2 running tasks will be stopped and resume after the restart')
    await userEvent.click(screen.getByTestId('restart-confirm'))
    await waitFor(() => expect(m.applyUpdate).toHaveBeenCalledWith(false, true))
  })

  it('is disabled with the reason when the checkout is blocked', async () => {
    m.getUpdate.mockResolvedValue({ ...base, status: 'blocked', reason: 'tracked files have uncommitted changes' })
    renderApp(<RestartButton />)
    await waitFor(() => expect(screen.getByTestId('restart-why')).toHaveTextContent('uncommitted changes'))
    expect(screen.getByTestId('restart-now')).toBeDisabled()
  })
})

describe('RestartButton dialog text', () => {
  async function dialogText(update: Partial<UpdateState>, running: number) {
    m.getUpdate.mockResolvedValue({ ...base, ...update })
    m.listRepos.mockResolvedValue({ repos: [], last_repo: null, running_total: running, max_concurrent_total: 5 })
    renderApp(<RestartButton />)
    const btn = await screen.findByTestId('restart-now')
    await waitFor(() => expect(btn).toBeEnabled())
    await waitFor(() => expect(m.listRepos).toHaveBeenCalled())
    await userEvent.click(btn)
    return screen.findByTestId('restart-dialog-text')
  }

  it('says that a running merge is stopped and retried once', async () => {
    const text = await dialogText({ merging: 1 }, 0)
    await waitFor(() => expect(text).toHaveTextContent('1 PR merge in progress will be stopped; each is retried once automatically after the restart.'))
    expect(text).not.toHaveTextContent('No tasks are running.')
  })

  it('says "No tasks are running." only when nothing runs and nothing merges', async () => {
    const text = await dialogText({ merging: 0 }, 0)
    await waitFor(() => expect(text).toHaveTextContent('No tasks are running.'))
    expect(text).not.toHaveTextContent('retried')
  })
})
