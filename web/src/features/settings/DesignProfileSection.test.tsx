import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { toast } from 'sonner'
import { api } from '@/lib/api/client'
import type { DesignProfileState } from '@/lib/api/types'
import { DesignProfileSection } from './DesignProfileSection'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getAttention: vi.fn(), getDesignProfile: vi.fn(), refreshDesignProfile: vi.fn(), uploadProfileScreenshot: vi.fn(),
      deleteProfileScreenshot: vi.fn(), profileScreenshotUrl: (repo: string, id: string) => `/shots/${repo}/${id}`,
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const BASE: DesignProfileState = {
  exists: false, status: 'missing', made_at: null, stale: false, changed_files: [], note: '', summary: '', css_bytes: 0,
  screenshots: [], running: false, error: null, recognisable: true, cost_usd: 0,
}
const OK: DesignProfileState = {
  ...BASE, exists: true, status: 'ok', made_at: '2026-01-02T10:00:00Z', summary: 'Blue primary, 8px radius.', css_bytes: 2400, cost_usd: 0.31,
}

function renderIt() {
  return renderApp(<DesignProfileSection repo="widgets" />)
}

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
})

describe('DesignProfileSection', () => {
  it('offers to make a profile when there is none', async () => {
    m.getDesignProfile.mockResolvedValue(BASE)
    m.refreshDesignProfile.mockResolvedValue({ ...BASE, running: true })
    renderIt()
    expect(await screen.findByTestId('design-profile-missing')).toBeInTheDocument()
    expect(screen.getByTestId('design-profile-status')).toHaveTextContent('Not made yet')
    await userEvent.click(screen.getByRole('button', { name: 'Make the profile' }))
    await waitFor(() => expect(m.refreshDesignProfile).toHaveBeenCalledWith('widgets'))
    expect(await screen.findByRole('button', { name: 'Making the profile…' })).toBeDisabled()
  })

  it('shows a made profile with its summary', async () => {
    m.getDesignProfile.mockResolvedValue(OK)
    renderIt()
    expect(await screen.findByTestId('design-profile-summary')).toHaveTextContent('Blue primary')
    expect(screen.getByTestId('design-profile-status')).toHaveTextContent('Made from the app')
    expect(screen.queryByTestId('design-profile-stale')).toBeNull()
    expect(screen.getByRole('button', { name: 'Refresh profile' })).toBeEnabled()
  })

  it('says so when the repo has no recognisable styling', async () => {
    m.getDesignProfile.mockResolvedValue({ ...OK, status: 'neutral', recognisable: false, summary: '' })
    renderIt()
    expect(await screen.findByTestId('design-profile-note')).toHaveTextContent('neutral look')
    expect(screen.getByTestId('design-profile-status')).toHaveTextContent('Neutral')
  })

  it('offers a refresh when the styling changed', async () => {
    m.getDesignProfile.mockResolvedValue({ ...OK, stale: true, changed_files: ['web/src/index.css'] })
    m.refreshDesignProfile.mockResolvedValue({ ...OK, running: true })
    renderIt()
    const banner = await screen.findByTestId('design-profile-stale')
    expect(banner).toHaveTextContent('web/src/index.css')
    await userEvent.click(screen.getByRole('button', { name: 'Refresh now' }))
    await waitFor(() => expect(m.refreshDesignProfile).toHaveBeenCalled())
  })

  it('uploads and removes a screenshot', async () => {
    m.getDesignProfile.mockResolvedValue({ ...OK, screenshots: [{ id: 'aaaaaaaaaaaa.png', name: 'home.png', bytes: 10 }] })
    m.uploadProfileScreenshot.mockResolvedValue({ id: 'bbbbbbbbbbbb.png', name: 'new.png', bytes: 9 })
    m.deleteProfileScreenshot.mockResolvedValue(undefined)
    renderIt()
    expect(await screen.findByAltText('home.png')).toHaveAttribute('src', '/shots/widgets/aaaaaaaaaaaa.png')
    const file = new File([new Uint8Array([1, 2, 3])], 'new.png', { type: 'image/png' })
    await userEvent.upload(screen.getByTestId('design-profile-file'), file)
    await waitFor(() => expect(m.uploadProfileScreenshot).toHaveBeenCalledWith('widgets', file))
    await userEvent.click(screen.getByRole('button', { name: 'Remove screenshot home.png' }))
    await waitFor(() => expect(m.deleteProfileScreenshot).toHaveBeenCalledWith('widgets', 'aaaaaaaaaaaa.png'))
  })

  it('uploads several files one after the other and reports once', async () => {
    m.getDesignProfile.mockResolvedValue(OK)
    m.uploadProfileScreenshot
      .mockResolvedValueOnce({ id: 'a'.repeat(12) + '.png', name: 'a.png', bytes: 1 })
      .mockRejectedValueOnce(new Error('too big'))
      .mockResolvedValueOnce({ id: 'c'.repeat(12) + '.png', name: 'c.png', bytes: 1 })
    renderIt()
    await screen.findByTestId('design-profile-file')
    const files = ['a', 'b', 'c'].map((n) => new File([new Uint8Array([1])], `${n}.png`, { type: 'image/png' }))
    await userEvent.upload(screen.getByTestId('design-profile-file'), files)
    await waitFor(() => expect(toast.error).toHaveBeenCalledTimes(1))
    expect(toast.error).toHaveBeenCalledWith('2 of 3 added', { description: 'too big' })
    expect(m.uploadProfileScreenshot).toHaveBeenCalledTimes(3)
  })

  it('disables adding at the limit', async () => {
    const screenshots = Array.from({ length: 8 }, (_, i) => ({ id: `${i}`.repeat(12) + '.png', name: `s${i}.png`, bytes: 1 }))
    m.getDesignProfile.mockResolvedValue({ ...OK, screenshots })
    renderIt()
    expect(await screen.findByRole('button', { name: 'Add screenshots' })).toBeDisabled()
  })

  it('shows a failed refresh and keeps the profile', async () => {
    m.getDesignProfile.mockResolvedValue({ ...OK, error: 'the profile was not accepted: it uses @import' })
    renderIt()
    expect(await screen.findByTestId('design-profile-failed')).toHaveTextContent('previous profile is kept')
    expect(screen.getByTestId('design-profile-summary')).toBeInTheDocument()
  })

  it('shows a load error with a retry', async () => {
    m.getDesignProfile.mockRejectedValueOnce(new Error('boom')).mockResolvedValue(OK)
    renderIt()
    expect(await screen.findByTestId('design-profile-error')).toHaveTextContent('boom')
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByTestId('design-profile-summary')).toBeInTheDocument()
  })
})
