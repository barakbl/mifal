import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { makeAttention, makeItem } from './fixtures'
import { InboxSection } from './InboxSection'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getAttention: vi.fn(), listRepos: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue(makeList([makeRepo()]))
})

describe('InboxSection', () => {
  it('a failed fetch shows a note with Retry and a link to the inbox, and Retry loads the rows', async () => {
    m.getAttention.mockRejectedValueOnce(new Error('offline')).mockResolvedValue(makeAttention([makeItem()]))
    renderApp(<InboxSection />, { path: '/', route: '/' })
    const note = await screen.findByTestId('inbox-section-error', undefined, { timeout: 5000 })
    expect(note).toHaveTextContent('Could not load what needs you.')
    expect(screen.getByRole('link', { name: 'Open the inbox' })).toHaveAttribute('href', '/inbox')
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByTestId('inbox-section')).toBeInTheDocument()
  })
})
