import { screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { RUNTIME, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { BoardBanners } from './Banners'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

function renderBanners(extra: Partial<typeof RUNTIME>) {
  return renderApp(<BoardBanners runtime={{ ...RUNTIME, has_profile: true, ...extra }} workflow="default" />, {
    path: '/r/widgets/w/default', route: '/r/:repo/w/:workflow',
  })
}

beforeEach(() => {
  stubMatchMedia()
})

describe('UsageLimitBanner (#398)', () => {
  it('says when mifal resumes and how many runs wait', () => {
    renderBanners({ usage_limit_until: '2026-12-04T17:21:00+00:00', usage_limit_waiting: 3 })
    const banner = screen.getByTestId('usage-limit-banner')
    expect(banner).toHaveTextContent('Claude usage limit reached; mifal resumes at')
    expect(banner).toHaveTextContent('(3 runs waiting)')
  })

  it('is absent when no limit is in effect', () => {
    renderBanners({ usage_limit_until: null })
    expect(screen.queryByTestId('usage-limit-banner')).toBeNull()
  })
})
