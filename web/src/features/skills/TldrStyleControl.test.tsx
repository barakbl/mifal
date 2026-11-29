import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { GlobalSettings } from '@/lib/api/types'
import { TldrStyleControl } from './TldrStyleControl'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getGlobalSettings: vi.fn(), saveGlobalSettings: vi.fn(), listRepos: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>
const SETTINGS = { poll_interval_s: 60, tldr_style: 'technical' } as unknown as GlobalSettings

describe('TldrStyleControl', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    stubMatchMedia()
    m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
    m.getGlobalSettings.mockResolvedValue(SETTINGS)
  })

  it('shows the saved style and saves the other one', async () => {
    m.saveGlobalSettings.mockResolvedValue({ ...SETTINGS, tldr_style: 'human' })
    renderApp(<TldrStyleControl />, { path: '/', route: '/' })
    const trigger = await screen.findByTestId('tldr-style-select')
    await waitFor(() => expect(trigger).toHaveTextContent('Short technical'))
    await userEvent.click(trigger)
    await userEvent.click(await screen.findByRole('option', { name: 'Plain language' }))
    await waitFor(() => expect(m.saveGlobalSettings).toHaveBeenCalledWith({ ...SETTINGS, tldr_style: 'human' }))
  })
})
