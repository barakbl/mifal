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
  return { ...mod, api: { getProfile: vi.fn(), overrideBaseHealth: vi.fn(), rerunBaseHealth: vi.fn() } }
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
    expect(screen.getByTestId('base-red-banner')).toHaveTextContent('Merging is paused: test failed on main (abc1234)')
    expect(screen.getByTestId('base-red-banner')).not.toHaveTextContent('`')
    expect(screen.getByTestId('base-red-banner').querySelector('code')).toHaveTextContent('test')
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

  it('says that main is being re-checked while our own rerun runs, and that mifal re-runs by itself', () => {
    renderBanners({ ...RED, state: 'running', settled: false, checks_failed: [] })
    const b = screen.getByTestId('base-red-banner')
    expect(b).toHaveTextContent('main is being re-checked')
    expect(b).not.toHaveTextContent('CI failed')
    expect(screen.getByTestId('base-red-rerunning')).toHaveTextContent('mifal is re-running the failed jobs')
    expect(screen.queryByTestId('base-red-rerun')).toBeNull()
  })

  it('offers Re-run failed jobs only once settled, and says what it is doing while it runs', async () => {
    let done: (v: unknown) => void = () => {}
    m.rerunBaseHealth.mockReturnValue(new Promise((r) => { done = r }))
    renderBanners({ ...RED, settled: true })
    expect(screen.queryByTestId('base-red-rerunning')).toBeNull()
    await userEvent.click(screen.getByTestId('base-red-rerun'))
    await waitFor(() => expect(screen.getByTestId('base-red-rerun')).toHaveTextContent('Re-running…'))
    done({})
  })

  it('keeps a failed rerun or override on the banner', async () => {
    m.rerunBaseHealth.mockRejectedValue(new Error('GitHub refused the rerun'))
    renderBanners({ ...RED, settled: true })
    await userEvent.click(screen.getByTestId('base-red-rerun'))
    expect(await screen.findByTestId('base-red-error')).toHaveTextContent('GitHub refused the rerun')
  })

  it('says when main was last read', () => {
    renderBanners({ ...RED, checked_at: new Date(Date.now() - 5 * 60_000).toISOString() })
    expect(screen.getByTestId('base-red-checked')).toHaveTextContent('Checked 5m ago')
    renderBanners({ ...RED })
    expect(screen.getAllByTestId('base-red-checked')).toHaveLength(1) // none without checked_at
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
