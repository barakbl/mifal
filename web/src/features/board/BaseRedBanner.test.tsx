import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { RUNTIME, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { BaseHealth } from '@/lib/api/types'
import { BoardBanners } from './Banners'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getProfile: vi.fn(), overrideBaseHealth: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const RED: BaseHealth = {
  sha: 'abc1234def5678', short_sha: 'abc1234', branch: 'main', state: 'red', paused: true, overridden: false,
  checks_failed: ['test'], run_id: 77, run_url: 'https://github.com/acme/widgets/actions/runs/77',
}

function renderBanners(health: BaseHealth | null) {
  return renderApp(<BoardBanners runtime={{ ...RUNTIME, has_profile: true }} baseHealth={health} workflow="default" />, {
    path: '/r/widgets/w/default', route: '/r/:repo/w/:workflow',
  })
}

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
})

describe('BaseRedBanner', () => {
  it('says what failed on main, links the run and offers Merge anyway, all visible without hover', () => {
    renderBanners(RED)
    expect(screen.getByTestId('base-red-banner')).toHaveTextContent('Merging is paused: `test` failed on main (abc1234)')
    const link = screen.getByTestId('base-red-run')
    expect(link).toHaveAttribute('href', RED.run_url)
    expect(link).toHaveAttribute('rel', expect.stringContaining('noopener'))
    expect(screen.getByTestId('base-red-override')).toBeVisible()
  })

  it('asks for a confirmation before it lifts the pause for that commit', async () => {
    m.overrideBaseHealth.mockResolvedValue({})
    renderBanners(RED)
    await userEvent.click(screen.getByTestId('base-red-override'))
    expect(m.overrideBaseHealth).not.toHaveBeenCalled()
    await userEvent.click(await screen.findByTestId('base-red-confirm-go'))
    await waitFor(() => expect(m.overrideBaseHealth).toHaveBeenCalledWith('widgets', 'default', RED.sha))
  })

  it.each([
    ['not paused', { ...RED, paused: false, state: 'running' as const }],
    ['overridden', { ...RED, paused: false, overridden: true }],
    ['unknown', null],
  ])('shows nothing when %s', (_name, health) => {
    renderBanners(health)
    expect(screen.queryByTestId('base-red-banner')).toBeNull()
  })
})
