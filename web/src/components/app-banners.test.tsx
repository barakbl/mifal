import { screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { UpdateState } from '@/lib/api/types'
import { AppBanners } from './app-banners'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getUpdate: vi.fn(), getOwner: vi.fn(), applyUpdate: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const update: UpdateState = {
  status: 'available', mode: 'notify', reason: null, blocker: null, command: null, behind: 2, commits: [],
  current: 'aaa', target: 'bbb', needs_restart: true, needs_reload: false, running: 0, merging: 0, step: null, error: null, boot_id: 'boot-1',
}
const upToDate: UpdateState = { ...update, status: 'up_to_date' }
const bannerH = () => document.documentElement.style.getPropertyValue('--banner-h')

let observers: Array<() => void> = []
beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  observers = []
  vi.stubGlobal('ResizeObserver', class {
    constructor(cb: () => void) { observers.push(cb) }
    observe() {}
    disconnect() {}
  })
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('AppBanners', () => {
  it('publishes the height of the owner banner alone, and clears it on unmount', async () => {
    const height = vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockReturnValue(45)
    m.getUpdate.mockResolvedValue(upToDate)
    m.getOwner.mockResolvedValue({ state: 'off' })
    const view = renderApp(<AppBanners />)
    await screen.findByTestId('owner-off-banner')
    // the wrapper is measured again when a banner arrives
    observers.forEach((cb) => cb())
    expect(bannerH()).toBe('45px')
    view.unmount()
    expect(bannerH()).toBe('')
    height.mockRestore()
  })

  it('holds both banners when both show', async () => {
    m.getUpdate.mockResolvedValue(update)
    m.getOwner.mockResolvedValue({ state: 'off' })
    renderApp(<AppBanners />)
    const wrapper = await screen.findByTestId('app-banners')
    await screen.findByTestId('owner-off-banner')
    await screen.findByTestId('update-banner')
    expect(wrapper).toContainElement(screen.getByTestId('update-banner'))
    expect(wrapper).toContainElement(screen.getByTestId('owner-off-banner'))
  })

  it('publishes 0px when no banner shows', async () => {
    m.getUpdate.mockResolvedValue(upToDate)
    m.getOwner.mockResolvedValue({ state: 'on' })
    renderApp(<AppBanners />)
    await screen.findByTestId('app-banners')
    expect(bannerH()).toBe('0px')
  })
})
