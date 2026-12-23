import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { Idea } from '@/lib/api/types'
import { makeIdea } from '../fixtures'
import IdeaDetailPage from './IdeaDetailPage'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      listRepos: vi.fn(), getIdea: vi.fn(), patchIdea: vi.fn(), closeIdea: vi.fn(), reopenIdea: vi.fn(), deleteIdea: vi.fn(),
      ideaBriefVersions: vi.fn(), saveIdeaBrief: vi.fn(), addIdeaNote: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const BRIEF = '## Problem\nCarts vanish\n\n## Scope\nOnly the cart'
const show = (over: Partial<Idea> = {}) => {
  const idea = makeIdea(7, { title: 'Saved carts', ...over })
  m.getIdea.mockResolvedValue(idea)
  return renderApp(<IdeaDetailPage />, { path: '/r/widgets/ideas/7', route: '/r/:repo/ideas/:id' })
}

beforeEach(() => {
  vi.clearAllMocks()
  stubMatchMedia(false)
  m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
  m.ideaBriefVersions.mockResolvedValue({ versions: [] })
})

describe('IdeaDetailPage', () => {
  it('shows the title, chips, source and the six regions of a Spark', async () => {
    show({ source_kind: 'telegram', source_detail: 'voice note', tags: ['ui'] })
    expect(await screen.findByTestId('idea-title')).toHaveTextContent('Saved carts')
    expect(screen.getByTestId('stepper-spark')).toHaveAttribute('aria-checked', 'true')
    expect(screen.getByTestId('idea-source')).toHaveTextContent('Captured from Telegram · voice note')
    expect(screen.getByTestId('brief-empty')).toHaveTextContent('No brief yet')
    for (const id of ['idea-notes', 'idea-files', 'sketch-tile', 'idea-links', 'idea-cost']) expect(screen.getByTestId(id)).toBeInTheDocument()
    expect(screen.getByTestId('idea-cost')).toHaveTextContent('$0.00 total')
  })

  it('shows a run source with its ticket linked and what it means', async () => {
    show({ source_kind: 'run', source_detail: 'run #118 · reviewer finding' })
    const banner = await screen.findByTestId('idea-source')
    expect(banner).toHaveTextContent('Captured from A run · run #118 · reviewer finding')
    expect(banner).toHaveTextContent('Saved from run #118 with Save as idea. The text is kept as written.')
  })

  it('suggests Ready and only the click confirms it', async () => {
    m.patchIdea.mockResolvedValue(makeIdea(7))
    show({ maturity: 'shaping', ready_suggested: true, brief: BRIEF, brief_versions: 1 })
    const banner = await screen.findByTestId('ready-banner')
    expect(m.patchIdea).not.toHaveBeenCalled()
    await userEvent.click(within(banner).getByRole('button', { name: 'Mark Ready' }))
    await waitFor(() => expect(m.patchIdea).toHaveBeenCalledWith(expect.any(String), 7, { maturity: 'ready' }))
  })

  it('"Not yet" hides the suggestion without changing anything', async () => {
    show({ maturity: 'shaping', ready_suggested: true })
    await userEvent.click(await screen.findByRole('button', { name: 'Not yet' }))
    expect(screen.queryByTestId('ready-banner')).toBeNull()
    expect(m.patchIdea).not.toHaveBeenCalled()
  })

  it('In work shows the ticket, named icon actions and no Move to Triage', async () => {
    show({ maturity: 'in_work', ticket_number: 123, ticket_numbers: [123], ticket_state: 'open' })
    expect(await screen.findByTestId('ticket-banner')).toHaveTextContent('In work → #123')
    expect(screen.getByTestId('ticket-banner')).toHaveTextContent('open')
    const row = screen.getByTestId('idea-action-row')
    const buttons = within(row).getAllByRole('button')
    expect(buttons.map((b) => b.getAttribute('aria-label'))).toEqual(['Close idea', 'Delete'])
    for (const b of buttons) expect(b.className).toContain('size-11')
    for (const b of within(screen.getByTestId('idea-jump-bar')).getAllByRole('button')) expect(b.className).toContain('h-11')
  })

  it('lists every ticket of a split idea', async () => {
    show({ maturity: 'in_work', ticket_number: 123, ticket_numbers: [123, 124, 125], ticket_state: 'open' })
    const banner = await screen.findByTestId('ticket-banner')
    expect(banner).toHaveTextContent('split into 3 tickets')
    expect(within(banner).getAllByTestId('ticket-line').map((l) => l.textContent)).toEqual(['#123open', '#124open', '#125open'].map((t) => expect.stringContaining(t.slice(0, 4))))
  })

  it('a ticket closed without merging offers Reopen idea and reopens nothing by itself', async () => {
    m.reopenIdea.mockResolvedValue(makeIdea(7))
    show({ maturity: 'in_work', ticket_number: 9, ticket_state: 'closed', ticket_closed_unmerged: true })
    const banner = await screen.findByTestId('ticket-closed-banner')
    expect(banner).toHaveTextContent('Ticket #9 was closed without merging')
    expect(m.reopenIdea).not.toHaveBeenCalled()
    await userEvent.click(within(banner).getByRole('button', { name: 'Reopen idea' }))
    await waitFor(() => expect(m.reopenIdea).toHaveBeenCalledWith(expect.any(String), 7))
  })

  it('a closed idea shows its reason and Reopen idea instead of Close', async () => {
    show({ maturity: 'closed', closed_reason: 'not now' })
    expect(await screen.findByTestId('closed-banner')).toHaveTextContent('not now')
    const names = within(screen.getByTestId('idea-action-row')).getAllByRole('button').map((b) => b.getAttribute('aria-label'))
    expect(names).toEqual(['Reopen idea', 'Delete'])
  })

  it('Close idea closes it', async () => {
    m.closeIdea.mockResolvedValue(makeIdea(7))
    show({ maturity: 'ready' })
    await userEvent.click(await screen.findByRole('button', { name: 'Close idea' }))
    await waitFor(() => expect(m.closeIdea).toHaveBeenCalledWith(expect.any(String), 7, ''))
  })

  it('Delete shows an undo bar; Undo brings the idea back and nothing was deleted', async () => {
    show({})
    await userEvent.click(await screen.findByRole('button', { name: 'Delete' }))
    expect(await screen.findByTestId('deleted-bar')).toHaveTextContent('Deleted “Saved carts”')
    await userEvent.click(screen.getByRole('button', { name: 'Undo' }))
    expect(await screen.findByTestId('idea-title')).toBeInTheDocument()
    expect(m.deleteIdea).not.toHaveBeenCalled()
  })

  it('leaving the page during the undo window sends the delete', async () => {
    m.deleteIdea.mockResolvedValue(undefined)
    const { router } = show({})
    await userEvent.click(await screen.findByRole('button', { name: 'Delete' }))
    await screen.findByTestId('deleted-bar')
    await router.navigate('/elsewhere')
    await waitFor(() => expect(m.deleteIdea).toHaveBeenCalledWith(expect.any(String), 7))
  })

  it('edits the brief and saves a new version', async () => {
    m.saveIdeaBrief.mockResolvedValue(makeIdea(7))
    m.ideaBriefVersions.mockResolvedValue({ versions: [{ version: 1, text: BRIEF, by: 'grill', created_at: '2026-12-01T10:00:00Z' }] })
    show({ maturity: 'shaping', brief: BRIEF, brief_versions: 1 })
    expect(await screen.findByTestId('brief-version')).toHaveTextContent(/v1 · .* · updated after a grill/)
    await userEvent.click(screen.getByRole('button', { name: /Edit/ }))
    const save = screen.getByRole('button', { name: 'Save as v2' })
    expect(save).toBeDisabled()
    await userEvent.type(screen.getByLabelText('Risks'), 'Stale data')
    await userEvent.click(save)
    await waitFor(() => expect(m.saveIdeaBrief).toHaveBeenCalledWith(expect.any(String), 7, expect.stringContaining('## Risks\nStale data')))
  })

  it('says so when the idea does not exist', async () => {
    const { HttpError } = await vi.importActual<typeof import('@/lib/api/client')>('@/lib/api/client')
    m.getIdea.mockRejectedValue(new HttpError(404, 'no idea #7'))
    renderApp(<IdeaDetailPage />, { path: '/r/widgets/ideas/7', route: '/r/:repo/ideas/:id' })
    expect(await screen.findByTestId('idea-missing')).toHaveTextContent('No idea #7')
  })
})
