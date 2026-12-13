import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { RUNTIME, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { profileView } from '@/features/knowledge/testData'
import { api } from '@/lib/api/client'
import { BoardBanners } from './Banners'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getProfile: vi.fn(), explore: vi.fn(), pauseRuntime: vi.fn(), resumeRuntime: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const store = new Map<string, string>()
const memoryStorage = { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v), removeItem: (k: string) => void store.delete(k) }
const KEY = 'mifal:verify-banner-dismissed:widgets'
function renderBanners(runtime = RUNTIME) {
  return renderApp(<BoardBanners runtime={runtime} />, { path: '/r/widgets/w/default', route: '/r/:repo/w/:workflow' })
}

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  store.clear()
  vi.stubGlobal('localStorage', memoryStorage)
  m.getProfile.mockResolvedValue(profileView({ profile: null }))
})

describe('VerifyBanner', () => {
  it('asks to verify when there is no profile and a workflow is active, and starts verify mode', async () => {
    m.explore.mockResolvedValue({ ticket: 'explore', seq: 1 })
    renderBanners()
    expect(await screen.findByTestId('verify-banner')).toHaveTextContent('mifal hasn’t verified how to run this repo yet')
    await userEvent.click(screen.getByTestId('banner-verify'))
    await waitFor(() => expect(m.explore).toHaveBeenCalledWith('widgets', { mode: 'verify' }))
  })

  it('renders with the board when the runtime says there is no profile (no wait, so no layout shift)', () => {
    m.getProfile.mockReturnValue(new Promise(() => {})) // never resolves
    renderBanners({ ...RUNTIME, has_profile: false })
    expect(screen.getByTestId('verify-banner')).toHaveTextContent('mifal hasn’t verified how to run this repo yet')
  })

  it('never asks when the runtime says a profile exists', async () => {
    renderBanners({ ...RUNTIME, has_profile: true })
    await new Promise((r) => setTimeout(r, 20))
    expect(m.getProfile).not.toHaveBeenCalled()
    expect(screen.queryByTestId('verify-banner')).not.toBeInTheDocument()
  })

  it('is hidden with a profile, and without an active workflow (and does not even ask)', async () => {
    m.getProfile.mockResolvedValue(profileView())
    const a = renderBanners()
    await waitFor(() => expect(m.getProfile).toHaveBeenCalled())
    expect(screen.queryByTestId('verify-banner')).not.toBeInTheDocument()
    a.unmount()
    m.getProfile.mockClear()
    renderBanners({ ...RUNTIME, active_workflows: [] })
    await new Promise((r) => setTimeout(r, 20))
    expect(m.getProfile).not.toHaveBeenCalled()
    expect(screen.queryByTestId('verify-banner')).not.toBeInTheDocument()
  })

  it('dismissing hides it for this repo and remembers across mounts', async () => {
    const a = renderBanners()
    await userEvent.click(await screen.findByTestId('banner-verify-dismiss'))
    expect(screen.queryByTestId('verify-banner')).not.toBeInTheDocument()
    expect(window.localStorage.getItem(KEY)).toBe('1')
    a.unmount()
    renderBanners()
    await new Promise((r) => setTimeout(r, 20))
    expect(screen.queryByTestId('verify-banner')).not.toBeInTheDocument()
  })

  it('while verifying it links to the run instead of offering Verify', async () => {
    m.getProfile.mockResolvedValue(profileView({ profile: null, verifying: true, explore_run: { ticket: 'explore', seq: 2, from_step: null } }))
    renderBanners()
    expect(await screen.findByTestId('verify-banner')).toHaveTextContent('Verifying how this repo runs')
    expect(screen.queryByTestId('banner-verify')).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'View run' })).toHaveAttribute('href', '/r/widgets/runs/explore/2')
  })

  it('works when localStorage throws', async () => {
    const blocked = () => { throw new Error('blocked') }
    vi.stubGlobal('localStorage', { getItem: blocked, setItem: blocked, removeItem: blocked })
    renderBanners()
    await userEvent.click(await screen.findByTestId('banner-verify-dismiss'))
    expect(screen.queryByTestId('verify-banner')).not.toBeInTheDocument()
  })
})

describe('QuarantineBanner', () => {
  const renderWith = (n: number) =>
    renderApp(<BoardBanners runtime={RUNTIME} quarantineOverdue={n} />, { path: '/r/widgets/w/default', route: '/r/:repo/w/:workflow' })

  it('warns about tests quarantined for over 7 days and links to the registry', async () => {
    renderWith(2)
    const banner = await screen.findByTestId('quarantine-banner')
    expect(banner).toHaveTextContent('2 tests quarantined for over 7 days')
    expect(screen.getByRole('link', { name: 'Flaky tests' })).toHaveAttribute('href', '/r/widgets/logs#flaky-tests')
  })

  it('says "1 test" for one', async () => {
    renderWith(1)
    expect(await screen.findByTestId('quarantine-banner')).toHaveTextContent('1 test quarantined for over 7 days')
  })

  it('shows nothing when none is overdue', async () => {
    renderWith(0)
    await screen.findByTestId('verify-banner')
    expect(screen.queryByTestId('quarantine-banner')).toBeNull()
  })
})

describe('FlakeBudgetBanner', () => {
  const renderWith = (budget: { pushes: number; retried: number; share: number; active: number; banner: boolean }) =>
    renderApp(<BoardBanners runtime={RUNTIME} flakeBudget={budget} />, { path: '/r/widgets/w/default', route: '/r/:repo/w/:workflow' })

  it('still reads from a payload without limits (an older server)', async () => {
    renderWith({ pushes: 40, retried: 3, share: 0.075, active: 6, banner: true })
    const banner = await screen.findByTestId('flake-budget-banner')
    expect(banner).toHaveTextContent('7.5% of main pushes in 7 days needed a retry')
    expect(banner).toHaveTextContent('6 active flaky tests')
    expect(screen.getByRole('link', { name: 'Flaky tests' })).toHaveAttribute('href', '/r/widgets/logs#flaky-tests')
  })

  it('shows nothing inside the budget', async () => {
    renderWith({ pushes: 40, retried: 0, share: 0, active: 1, banner: false })
    await screen.findByTestId('verify-banner')
    expect(screen.queryByTestId('flake-budget-banner')).toBeNull()
  })
})

describe('FlakeBudgetBanner', () => {
  const budget = { pushes: 50, retried: 0, share: 0, active: 6, banner: true, max_share: 0.02, max_active: 5, over_share: false, over_active: true }
  const render = (b: typeof budget) =>
    renderApp(<BoardBanners runtime={{ ...RUNTIME, has_profile: true }} flakeBudget={b} quarantineOverdue={1} />, { path: '/r/widgets/w/default', route: '/r/:repo/w/:workflow' })

  it('leads with the active count when only it is over, with the server limit, and never says 0%', () => {
    render(budget)
    const t = screen.getByTestId('flake-budget-banner')
    expect(t).toHaveTextContent('6 active flaky tests; the limit is 5.')
    expect(t.textContent?.indexOf('6 active')).toBeLessThan(t.textContent?.indexOf('main pushes') ?? 0)
  })

  it('leads with the share when it is the limit that was crossed, using the limits from the payload', () => {
    render({ ...budget, share: 0.034, active: 2, max_share: 0.03, max_active: 9, over_share: true, over_active: false })
    const t = screen.getByTestId('flake-budget-banner')
    expect(t).toHaveTextContent('3.4% of main pushes in 7 days needed a retry; the limit is 3%.')
    expect(t).toHaveTextContent('2 active flaky tests (limit 9)')
    expect(t).not.toHaveTextContent('2%')
  })

  it('links to the flaky panel on the Logs page, like the quarantine banner', () => {
    render(budget)
    for (const id of ['flake-budget-banner', 'quarantine-banner']) {
      expect(within(screen.getByTestId(id)).getByRole('link', { name: 'Flaky tests' })).toHaveAttribute('href', '/r/widgets/logs#flaky-tests')
    }
  })
})
