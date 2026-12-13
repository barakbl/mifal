import { screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { RUNTIME, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import type { DiskBanner } from '@/lib/api/types'
import { BoardBanners } from './Banners'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

const LOW: DiskBanner = { free_gb: 4.2, need_gb: 10, reason: 'Waiting for disk space: 4.2 GB free, needs 10 GB' }

function renderBanners(disk: DiskBanner | null) {
  return renderApp(<BoardBanners runtime={{ ...RUNTIME, has_profile: true }} disk={disk} workflow="default" />, {
    path: '/r/widgets/w/default', route: '/r/:repo/w/:workflow',
  })
}

beforeEach(() => {
  stubMatchMedia()
})

describe('DiskBanner', () => {
  it('shows why nothing starts, always visible', () => {
    renderBanners(LOW)
    expect(screen.getByTestId('disk-banner')).toHaveTextContent('Waiting for disk space: 4.2 GB free, needs 10 GB')
  })

  it('says what to do and how long the wait lasts', () => {
    renderBanners(LOW)
    expect(screen.getByTestId('disk-banner')).toHaveTextContent('Free up disk space; this checks every minute.')
  })

  it('is absent when space is fine', () => {
    renderBanners(null)
    expect(screen.queryByTestId('disk-banner')).toBeNull()
  })
})
