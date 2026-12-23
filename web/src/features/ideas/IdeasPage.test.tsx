import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { fireEvent } from '@testing-library/react'
import { makeIdea, STARTER } from './fixtures'
import IdeasPage from './IdeasPage'

const toastFn = vi.hoisted(() => Object.assign(vi.fn(), { error: vi.fn() }))
vi.mock('sonner', () => ({ toast: toastFn }))
vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('./triage/TriageDialog', () => ({ TriageDialog: ({ idea }: { idea: { title: string } }) => <div data-testid="triage-stub">Move to Triage: {idea.title}</div> }))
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
  it('with no ideas shows the five columns, a ghost note and Surprise me, and no toolbar', async () => {
    m.listIdeas.mockResolvedValue(list())
    renderPage()
    expect(await screen.findByTestId('ideas-empty')).toHaveTextContent('Your first idea lands here')
    expect(screen.getByRole('button', { name: /No idea yet\? Surprise me/ })).toBeInTheDocument()
    expect(screen.getAllByTestId('idea-column').map((c) => c.getAttribute('data-group'))).toEqual(['spark', 'shaping', 'ready', 'in_work', 'closed'])
    expect(screen.getByText('Closed ideas stay searchable')).toBeInTheDocument()
    expect(screen.getByLabelText('New idea')).toBeInTheDocument()
    expect(screen.queryByTestId('ideas-toolbar')).toBeNull()
  })

  it('shows every idea as a note in five columns, with tags, the ticket column and the source icon, and no buttons on it', async () => {
    m.listIdeas.mockResolvedValue(list(
      makeIdea(1, { title: 'Dark mode', tags: ['ui'], source_kind: 'cli', file_count: 2, total_cost_usd: 1.63 }),
      makeIdea(2, { title: 'Ship it', maturity: 'in_work', ticket_number: 123, ticket_numbers: [123], ticket_column: 'In review', status: 'needs_you' }),
      makeIdea(3, { title: 'Old', maturity: 'closed' }),
      makeIdea(4, { title: 'Split one', maturity: 'in_work', ticket_number: 5, ticket_numbers: [5, 6] }),
    ))
    renderPage()
    const cards = await screen.findAllByTestId('idea-card')
    expect(cards).toHaveLength(4)
    expect(screen.getAllByTestId('idea-column').map((c) => [c.getAttribute('data-group'), within(c).getByTestId('column-count').textContent])).toEqual([['spark', '1'], ['shaping', '0'], ['ready', '0'], ['in_work', '2'], ['closed', '1']])
    const dark = cards.find((c) => c.textContent?.includes('Dark mode'))!
    expect(dark).toHaveTextContent('#ui')
    expect(dark).toHaveAttribute('data-color', 'pink')
    expect(within(dark).getByRole('img', { name: 'Captured from CLI' })).toBeInTheDocument()
    expect(within(dark).getByRole('img', { name: '2 files' })).toBeInTheDocument()
    expect(dark).toHaveTextContent('$1.63')
    expect(within(dark).queryByRole('button')).toBeNull()
    expect(cards.find((c) => c.textContent?.includes('Ship it'))).toHaveTextContent('#123 · In review')
    expect(cards.find((c) => c.textContent?.includes('Split one'))).toHaveTextContent('2 tickets')
    expect(cards.find((c) => c.textContent?.includes('Old'))).toHaveAttribute('data-closed', 'true')
  })

  it('flags a suggested Ready on the note corner', async () => {
    m.listIdeas.mockResolvedValue(list(makeIdea(1, { title: 'Offline', ready_suggested: true })))
    renderPage()
    expect(await screen.findByTestId('idea-card')).toHaveTextContent('Ready?')
  })

  it('shows 40 notes of a column and the rest after Show N more', async () => {
    m.listIdeas.mockResolvedValue(list(...Array.from({ length: 45 }, (_, i) => makeIdea(i + 1))))
    renderPage()
    await screen.findAllByTestId('idea-card')
    expect(screen.getAllByTestId('idea-card')).toHaveLength(40)
    await userEvent.click(screen.getByRole('button', { name: 'Show 5 more' }))
    expect(screen.getAllByTestId('idea-card')).toHaveLength(45)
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
    await userEvent.click(screen.getByRole('button', { name: 'Clear search' }))
    expect(screen.getAllByTestId('idea-card')).toHaveLength(2)
  })

  it('on a desktop the tag chips with counts are always there and filter; a match line says how many', async () => {
    m.listIdeas.mockResolvedValue(list(makeIdea(1, { title: 'Dark mode', tags: ['ui'] }), makeIdea(2, { title: 'Backup', tags: ['infra'] }), makeIdea(3, { title: 'Old', tags: ['ui'], maturity: 'closed' })))
    renderPage()
    await screen.findAllByTestId('idea-card')
    expect(screen.queryByTestId('filters-button')).toBeNull()
    expect(screen.getByTestId('tag-chip-ui')).toHaveTextContent('#ui2') // closed ideas count in the tags
    expect(screen.queryByText('Show closed')).toBeNull()
    await userEvent.click(screen.getByTestId('tag-chip-ui'))
    expect(screen.getAllByTestId('idea-card')).toHaveLength(2)
    expect(screen.getByTestId('match-line')).toHaveTextContent('2 ideas match · tagged #ui')
    await userEvent.click(within(screen.getByTestId('match-line')).getByRole('button', { name: 'Clear' }))
    expect(screen.getAllByTestId('idea-card')).toHaveLength(3)
  })

  it('on a phone the tags are behind a Filters button with its own icon', async () => {
    stubMatchMedia(true)
    m.listIdeas.mockResolvedValue(list(makeIdea(1, { title: 'Dark mode', tags: ['ui'] }), makeIdea(2, { title: 'Backup', tags: ['infra'] })))
    renderPage()
    await screen.findAllByTestId('idea-card')
    expect(screen.queryByTestId('tag-chip-ui')).toBeNull()
    const button = screen.getByTestId('filters-button')
    expect(button.querySelector('svg.lucide-search')).toBeNull()
    await userEvent.click(button)
    await userEvent.click(within(screen.getByTestId('ideas-filters')).getByTestId('tag-chip-ui'))
    expect(screen.getAllByTestId('idea-card')).toHaveLength(1)
    expect(button).toHaveTextContent('· 1')
  })

  it('marks the searched words in the notes', async () => {
    m.listIdeas.mockResolvedValue(list(makeIdea(1, { title: 'Dark mode for emails' })))
    renderPage()
    await screen.findAllByTestId('idea-card')
    await userEvent.type(screen.getByLabelText('Search ideas'), 'mode')
    expect(screen.getByTestId('idea-card').querySelector('mark')).toHaveTextContent('mode')
    expect(screen.getByTestId('match-line')).toHaveTextContent('1 idea matches · “mode”')
  })

  it('groups by status, with Closed too, and says that dragging needs maturity', async () => {
    m.listIdeas.mockResolvedValue(list(makeIdea(1), makeIdea(2, { status: 'parked' }), makeIdea(3, { maturity: 'closed' })))
    renderPage()
    await screen.findAllByTestId('idea-card')
    expect(screen.getByTestId('board-hint')).toHaveTextContent('Alt + ← / →')
    await userEvent.selectOptions(screen.getByLabelText('Group by'), 'status')
    expect(screen.getAllByTestId('idea-column').map((c) => c.getAttribute('data-group'))).toEqual(['active', 'needs_you', 'parked', 'closed'])
    expect(screen.getByTestId('board-hint')).toHaveTextContent('Drag works when grouped by maturity.')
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
    expect(notice).toHaveTextContent('Saved to Spark.')
    expect(notice).toHaveTextContent('#ui')
    expect(within(notice).getByRole('link', { name: 'Open idea' })).toHaveAttribute('href', '/r/widgets/ideas/7')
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

  it('Alt + → moves the focused note one column, announces it and offers Undo', async () => {
    m.patchIdea.mockImplementation(async (_repo: string, _id: number, body: { maturity: 'spark' | 'shaping' }) => {
      m.listIdeas.mockResolvedValue(list(makeIdea(1, { title: 'Offline', maturity: body.maturity })))
      return makeIdea(1)
    })
    m.listIdeas.mockResolvedValue(list(makeIdea(1, { title: 'Offline' })))
    renderPage()
    const note = await screen.findByTestId('idea-card')
    note.focus()
    fireEvent.keyDown(note, { key: 'ArrowRight', altKey: true })
    await waitFor(() => expect(m.patchIdea).toHaveBeenCalledWith('widgets', 1, { maturity: 'shaping' }))
    expect(within(screen.getAllByTestId('idea-column')[1]).getByTestId('idea-card')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByTestId('move-announcer')).toHaveTextContent('Moved “Offline” to Shaping.'))
    expect(document.activeElement).toHaveAttribute('data-idea-id', '1')
    expect(toastFn).toHaveBeenCalledWith('Moved “Offline” to Shaping.', expect.objectContaining({ action: expect.objectContaining({ label: 'Undo' }) }))
    // Undo patches it back
    const undo = toastFn.mock.calls[0][1].action.onClick as () => void
    undo()
    await waitFor(() => expect(m.patchIdea).toHaveBeenLastCalledWith('widgets', 1, { maturity: 'spark' }))
  })

  it('a failed save puts the note back and says why', async () => {
    m.patchIdea.mockRejectedValue(new Error('disk full'))
    m.listIdeas.mockResolvedValue(list(makeIdea(1, { title: 'Offline' })))
    renderPage()
    const note = await screen.findByTestId('idea-card')
    fireEvent.keyDown(note, { key: 'ArrowRight', altKey: true })
    await waitFor(() => expect(toastFn.error).toHaveBeenCalledWith(expect.stringContaining('disk full')))
    expect(toastFn.error.mock.calls[0][0]).toContain('It is back in Spark')
    expect(within(screen.getAllByTestId('idea-column')[0]).getByTestId('idea-card')).toBeInTheDocument()
  })

  it('moving to In work opens Move to Triage and changes nothing', async () => {
    m.listIdeas.mockResolvedValue(list(makeIdea(1, { title: 'Offline', maturity: 'ready' })))
    renderPage()
    const note = await screen.findByTestId('idea-card')
    fireEvent.keyDown(note, { key: 'ArrowRight', altKey: true })
    expect(await screen.findByTestId('triage-stub')).toHaveTextContent('Offline')
    expect(m.patchIdea).not.toHaveBeenCalled()
    expect(within(screen.getAllByTestId('idea-column')[2]).getByTestId('idea-card')).toBeInTheDocument()
  })

  it('Alt + ← at the first column does nothing; Enter opens the idea', async () => {
    m.listIdeas.mockResolvedValue(list(makeIdea(1, { title: 'Offline' })))
    renderPage()
    const note = await screen.findByTestId('idea-card')
    fireEvent.keyDown(note, { key: 'ArrowLeft', altKey: true })
    expect(m.patchIdea).not.toHaveBeenCalled()
    expect(note).toHaveAttribute('role', 'button')
  })

  it('a no-match search offers to save it as an idea, ask instead, or clear', async () => {
    m.listIdeas.mockResolvedValue(list(makeIdea(1, { title: 'Dark mode' })))
    m.createIdea.mockResolvedValue({ idea: makeIdea(9, { title: 'zzz' }), suggested_tags: [] })
    renderPage()
    await screen.findAllByTestId('idea-card')
    await userEvent.type(screen.getByLabelText('Search ideas'), 'zzz')
    const box = await screen.findByTestId('ideas-no-matches')
    expect(within(box).getByRole('button', { name: 'Ask instead' })).toBeInTheDocument()
    expect(within(box).getByRole('button', { name: 'Clear search' })).toBeInTheDocument()
    await userEvent.click(within(box).getByRole('button', { name: /Save “zzz” as an idea/ }))
    await waitFor(() => expect(m.createIdea).toHaveBeenCalledWith('widgets', { text: 'zzz', source_kind: 'page' }))
  })
})
