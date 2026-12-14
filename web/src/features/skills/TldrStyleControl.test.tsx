import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { GlobalSettings } from '@/lib/api/types'
import { TldrStyleControl } from './TldrStyleControl'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getGlobalSettings: vi.fn(), saveGlobalSettings: vi.fn(), listSkillRules: vi.fn(), listRepos: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>
const SETTINGS = { poll_interval_s: 60, tldr_style: 'technical' } as unknown as GlobalSettings

describe('TldrStyleControl', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    stubMatchMedia()
    m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
    m.getGlobalSettings.mockResolvedValue(SETTINGS)
    m.listSkillRules.mockResolvedValue([])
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

  it('saves on top of a fresh read of the settings, not the cached copy', async () => {
    const fresh = { ...SETTINGS, poll_interval_s: 90 } as unknown as GlobalSettings
    m.saveGlobalSettings.mockResolvedValue({ ...fresh, tldr_style: 'human' })
    renderApp(<TldrStyleControl />, { path: '/', route: '/' })
    const trigger = await screen.findByTestId('tldr-style-select')
    await waitFor(() => expect(trigger).toHaveTextContent('Short technical'))
    m.getGlobalSettings.mockResolvedValue(fresh)
    await userEvent.click(trigger)
    await userEvent.click(await screen.findByRole('option', { name: 'Plain language' }))
    await waitFor(() => expect(m.saveGlobalSettings).toHaveBeenCalledWith({ ...fresh, tldr_style: 'human' }))
  })

  it('says when the settings cannot be loaded and retries', async () => {
    m.getGlobalSettings.mockRejectedValueOnce(new Error('boom'))
    renderApp(<TldrStyleControl />, { path: '/', route: '/' })
    expect(await screen.findByTestId('tldr-style-error')).toHaveTextContent('boom')
    expect(screen.queryByTestId('tldr-style-select')).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(screen.getByTestId('tldr-style-select')).toHaveTextContent('Short technical'))
    expect(screen.queryByTestId('tldr-style-error')).toBeNull()
  })

  it('shows whether TL;DR is on and links to Where active', async () => {
    m.listSkillRules.mockResolvedValue([{ skill_id: 'tldr', scope: 'global', repo: null, chat_type: null, state: 'on' }])
    const open = vi.fn()
    renderApp(<TldrStyleControl onOpenWhereActive={open} />, { path: '/', route: '/' })
    expect(await screen.findByTestId('tldr-status')).toHaveTextContent('TL;DR is On globally')
    await userEvent.click(screen.getByTestId('tldr-where-active'))
    expect(open).toHaveBeenCalled()
  })

  it('shows Off when no rule turns it on', async () => {
    renderApp(<TldrStyleControl />, { path: '/', route: '/' })
    expect(await screen.findByTestId('tldr-status')).toHaveTextContent('TL;DR is Off globally')
    expect(screen.queryByTestId('tldr-where-active')).toBeNull()
  })
})
