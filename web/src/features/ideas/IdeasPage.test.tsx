import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { makeIdea, STARTER } from './fixtures'
import IdeasPage from './IdeasPage'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), listIdeas: vi.fn(), createIdea: vi.fn(), patchIdea: vi.fn(), deleteIdea: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const list = (...ideas: ReturnType<typeof makeIdea>[]) => ({ ideas, starter_tags: STARTER })
const renderPage = () => renderApp(<IdeasPage />, { path: '/r/widgets/ideas', route: '/r/:repo/ideas' })

beforeEach(() => {
  vi.clearAllMocks()
  stubMatchMedia(false)
  m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
})

describe('IdeasPage', () => {
  it('shows a prompt that points to the capture box when there are no ideas', async () => {
    m.listIdeas.mockResolvedValue(list())
    renderPage()
    expect(await screen.findByTestId('ideas-empty')).toHaveTextContent('first idea goes in the box above')
    expect(screen.getByLabelText('New idea')).toBeInTheDocument()
    expect(screen.queryByTestId('ideas-toolbar')).toBeNull()
  })

  it('shows the cards in columns by maturity with counts, tags, status and source', async () => {
    m.listIdeas.mockResolvedValue(list(
      makeIdea(1, { title: 'Dark mode', tags: ['ui'], source_kind: 'cli' }),
      makeIdea(2, { title: 'Ship it', maturity: 'in_work', ticket_number: 123, status: 'needs_you' }),
    ))
    renderPage()
    const cards = await screen.findAllByTestId('idea-card')
    expect(cards).toHaveLength(2)
    expect(screen.getAllByTestId('idea-column').map((c) => c.getAttribute('data-group'))).toEqual(['spark', 'shaping', 'ready', 'in_work'])
    const dark = cards.find((c) => c.textContent?.includes('Dark mode'))!
    expect(dark).toHaveTextContent('#ui')
    expect(within(dark).getByTestId('idea-source')).toHaveTextContent('CLI')
    expect(within(dark).getByTestId('idea-status')).toHaveTextContent('Active')
    const work = cards.find((c) => c.textContent?.includes('Ship it'))!
    expect(work).toHaveTextContent('#123')
    expect(within(work).getByTestId('idea-status')).toHaveTextContent('Needs you')
  })

  it('searches instantly over title, notes and tags and says when nothing matches', async () => {
    m.listIdeas.mockResolvedValue(list(makeIdea(1, { title: 'Dark mode', tags: ['ui'] }), makeIdea(2, { title: 'Backup', tags: ['infra'] })))
    renderPage()
    await screen.findAllByTestId('idea-card')
    await userEvent.type(screen.getByLabelText('Search ideas'), 'infra')
    expect(screen.getAllByTestId('idea-card')).toHaveLength(1)
    expect(m.listIdeas).toHaveBeenCalledTimes(1) // no round trip per keystroke
    await userEvent.clear(screen.getByLabelText('Search ideas'))
    await userEvent.type(screen.getByLabelText('Search ideas'), 'zzz')
    expect(await screen.findByTestId('ideas-no-matches')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /clear search/i }))
    expect(screen.getAllByTestId('idea-card')).toHaveLength(2)
  })

  it('filters by tag from the Filters panel; the button has no magnifier and hints that tags are in it', async () => {
    m.listIdeas.mockResolvedValue(list(makeIdea(1, { title: 'Dark mode', tags: ['ui'] }), makeIdea(2, { title: 'Backup', tags: ['infra'] })))
    const { container } = renderPage()
    await screen.findAllByTestId('idea-card')
    const button = screen.getByTestId('filters-button')
    expect(button).toHaveTextContent('tags')
    expect(button.querySelector('svg.lucide-search')).toBeNull()
    expect(container.querySelector('[data-testid="ideas-toolbar"] input + svg, svg.lucide-search')).not.toBe(button.querySelector('svg'))
    await userEvent.click(button)
    await userEvent.click(within(screen.getByTestId('ideas-filters')).getByRole('button', { name: /#ui/ }))
    expect(screen.getAllByTestId('idea-card')).toHaveLength(1)
    expect(button).toHaveTextContent('· 1')
  })

  it('groups by status', async () => {
    m.listIdeas.mockResolvedValue(list(makeIdea(1), makeIdea(2, { status: 'parked' })))
    renderPage()
    await screen.findAllByTestId('idea-card')
    await userEvent.selectOptions(screen.getByLabelText('Group by'), 'status')
    expect(screen.getAllByTestId('idea-column').map((c) => c.getAttribute('data-group'))).toEqual(['active', 'needs_you', 'parked'])
  })

  it('on a phone, search results open on the first group that has ideas, not an empty Spark tab', async () => {
    stubMatchMedia(true)
    m.listIdeas.mockResolvedValue(list(makeIdea(1, { title: 'Spark one' }), makeIdea(2, { title: 'Shaping match', maturity: 'shaping' })))
    renderPage()
    await screen.findAllByTestId('idea-card')
    await userEvent.type(screen.getByLabelText('Search ideas'), 'shaping')
    expect(screen.getByTestId('tab-shaping')).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByTestId('tab-spark')).toHaveTextContent('Spark0')
    expect(screen.getAllByTestId('idea-card')).toHaveLength(1)
  })

  it('captures an idea from the box and offers the suggested tags', async () => {
    m.listIdeas.mockResolvedValue(list())
    const created = makeIdea(7, { title: 'Fix the button', tags: ['ui', 'bug'] })
    m.createIdea.mockResolvedValue({ idea: created, suggested_tags: ['ui', 'bug'] })
    m.patchIdea.mockResolvedValue(created)
    renderPage()
    const box = await screen.findByLabelText('New idea')
    m.listIdeas.mockResolvedValue(list(created))
    await userEvent.type(box, 'Fix the button{Enter}')
    await waitFor(() => expect(m.createIdea).toHaveBeenCalledWith('widgets', { text: 'Fix the button', source_kind: 'page' }))
    const notice = await screen.findByTestId('idea-saved')
    expect(notice).toHaveTextContent('#ui')
    expect(box).toHaveValue('')
    await userEvent.click(within(notice).getByRole('button', { name: '#bug' }))
    await waitFor(() => expect(m.patchIdea).toHaveBeenCalledWith('widgets', 7, { tags: ['ui'] }))
  })

  it('keeps the text and shows the error under the box when saving fails', async () => {
    m.listIdeas.mockResolvedValue(list())
    m.createIdea.mockRejectedValue(new Error('disk full'))
    renderPage()
    const box = await screen.findByLabelText('New idea')
    await userEvent.type(box, 'My idea{Enter}')
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not save the idea: disk full')
    expect(box).toHaveValue('My idea')
  })

  it('does not call the server for a blank idea', async () => {
    m.listIdeas.mockResolvedValue(list())
    renderPage()
    await userEvent.type(await screen.findByLabelText('New idea'), '   {Enter}')
    expect(await screen.findByRole('alert')).toHaveTextContent('Write something first')
    expect(m.createIdea).not.toHaveBeenCalled()
  })

  it('confirms a suggested Ready, closes and reopens an idea', async () => {
    m.patchIdea.mockResolvedValue(makeIdea(1))
    m.listIdeas.mockResolvedValue(list(makeIdea(1, { title: 'Offline', ready_suggested: true }), makeIdea(2, { title: 'Old', maturity: 'closed' })))
    renderPage()
    await userEvent.click(await screen.findByRole('button', { name: 'Confirm Ready' }))
    await waitFor(() => expect(m.patchIdea).toHaveBeenCalledWith('widgets', 1, { maturity: 'ready' }))
    await userEvent.click(screen.getByRole('button', { name: 'Close: Offline' }))
    await waitFor(() => expect(m.patchIdea).toHaveBeenCalledWith('widgets', 1, { maturity: 'closed' }))
  })

  it('hides a deleted idea at once and sends the permanent delete when the page is left', async () => {
    m.deleteIdea.mockResolvedValue(undefined)
    m.listIdeas.mockResolvedValue(list(makeIdea(1, { title: 'Throwaway' }), makeIdea(2, { title: 'Keeper' })))
    const { unmount } = renderPage()
    await userEvent.click(await screen.findByRole('button', { name: 'Delete: Throwaway' }))
    expect(screen.getAllByTestId('idea-card')).toHaveLength(1)
    expect(m.deleteIdea).not.toHaveBeenCalled() // still inside the undo window
    unmount()
    await waitFor(() => expect(m.deleteIdea).toHaveBeenCalledWith('widgets', 1))
  })
})
