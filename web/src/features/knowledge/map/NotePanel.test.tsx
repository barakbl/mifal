import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import { brainMap, mapNote, noteDetail } from '../testData'
import { BrainMapView } from './BrainMap'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), getBrainMap: vi.fn(), putBrainMapPositions: vi.fn(), getBrainNote: vi.fn(), recheckBrainNote: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>
const ID = 'repos/acme/widgets/gotchas/uv'

function renderPanel(note: string | null = ID) {
  return renderApp(<BrainMapView view="map" onView={() => {}} />, { path: `/r/widgets/knowledge?view=map${note ? `&note=${encodeURIComponent(note)}` : ''}`, route: '/r/:repo/knowledge' })
}

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  window.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver
  Element.prototype.scrollIntoView = vi.fn()
  m.listRepos.mockResolvedValue(makeList([makeRepo()]))
  m.getBrainMap.mockResolvedValue(brainMap([
    mapNote({ id: ID }), mapNote({ id: 'repos/acme/widgets/conventions/c', title: 'Convention C', cluster: 'convention' }),
  ]))
  m.getBrainNote.mockResolvedValue(noteDetail())
})

describe('Brain map note panel', () => {
  it('opens for the note in the URL with the Overview', async () => {
    renderPanel()
    const panel = await screen.findByTestId('note-panel')
    expect(await within(panel).findByTestId('note-overview')).toHaveTextContent('Tests failed on a fresh checkout.')
    expect(m.getBrainNote).toHaveBeenCalledWith('widgets', ID)
    expect(within(panel).getByRole('link', { name: /open in obsidian/i })).toHaveAttribute('href', expect.stringContaining('obsidian://'))
    expect(within(panel).getByText('server/pyproject.toml: uv')).toBeInTheDocument()
    expect(within(panel).getByRole('button', { name: /sources \(1\)/i })).toBeInTheDocument()
    expect(within(panel).getByRole('button', { name: /ask about this note/i })).toBeInTheDocument()
    expect(within(panel).queryByRole('button', { name: /edit|retire|delete|approve|propose/i })).not.toBeInTheDocument()
  })

  it('does not open without a note in the URL', async () => {
    renderPanel(null)
    await screen.findByTestId('knowledge-map')
    expect(screen.queryByTestId('note-panel')).not.toBeInTheDocument()
    expect(m.getBrainNote).not.toHaveBeenCalled()
  })

  it('shows Usage, History and Links from the detail', async () => {
    renderPanel()
    await screen.findByTestId('note-overview')
    await userEvent.click(screen.getByRole('tab', { name: /usage/i }))
    expect(await screen.findByTestId('note-usage')).toHaveTextContent('03-coder')
    await userEvent.click(screen.getByRole('tab', { name: /history/i }))
    const hist = await screen.findByTestId('note-history')
    expect(hist).toHaveTextContent('confirmed')
    expect(hist).toHaveTextContent('abc1234')
    expect(hist).toHaveTextContent('2026-11-01 added uv')
    await userEvent.click(screen.getByRole('tab', { name: /links/i }))
    const links = await screen.findByTestId('note-links')
    expect(links).toHaveTextContent('Broken or ambiguous')
    expect(links).toHaveTextContent('2× together')
  })

  it('shows the empty usage state', async () => {
    m.getBrainNote.mockResolvedValue(noteDetail({ uses: [] }))
    renderPanel()
    await screen.findByTestId('note-overview')
    await userEvent.click(screen.getByRole('tab', { name: /usage/i }))
    expect(await screen.findByText('No agent has opened this note yet')).toBeInTheDocument()
  })

  it('reads the full text and goes back', async () => {
    renderPanel()
    await screen.findByTestId('note-overview')
    await userEvent.click(screen.getByRole('button', { name: /read the full note/i }))
    const full = await screen.findByTestId('note-full-text')
    expect(full).toHaveTextContent('uv run pytest')
    expect(within(full).getAllByRole('listitem')).toHaveLength(2)
    await userEvent.click(within(full).getByRole('button', { name: /back to overview/i }))
    expect(await screen.findByTestId('note-overview')).toBeInTheDocument()
  })

  it('opens another note from the Links tab (the URL changes)', async () => {
    const { router } = renderPanel()
    await screen.findByTestId('note-overview')
    await userEvent.click(screen.getByRole('tab', { name: /links/i }))
    await userEvent.click((await screen.findAllByRole('button', { name: /^Convention C/ }))[0])
    await waitFor(() => expect(router.state.location.search).toContain(encodeURIComponent('repos/acme/widgets/conventions/c')))
  })

  it('shows a loading skeleton', async () => {
    m.getBrainNote.mockReturnValue(new Promise(() => undefined))
    renderPanel()
    expect(await screen.findByTestId('note-loading')).toHaveAttribute('role', 'status')
  })

  it('says when the note is not in the vault, and closes', async () => {
    m.getBrainNote.mockRejectedValue(new HttpError(404, 'gone', 'not_found'))
    const { router } = renderPanel()
    const nf = await screen.findByTestId('note-not-found')
    expect(nf).toHaveTextContent('This note is not in the vault anymore')
    expect(nf).toHaveTextContent(ID)
    await userEvent.click(within(nf).getByRole('button', { name: /back to the map/i }))
    await waitFor(() => expect(router.state.location.search).not.toContain('note='))
  })

  it('shows a load error with Retry', async () => {
    m.getBrainNote.mockRejectedValueOnce(new HttpError(500, 'boom', 'internal'))
    renderPanel()
    expect(await screen.findByTestId('note-error')).toHaveTextContent('Could not load the note')
    await userEvent.click(screen.getByRole('button', { name: /retry/i }))
    expect(await screen.findByTestId('note-overview')).toBeInTheDocument()
  })

  it('queues a re-check and shows it', async () => {
    m.recheckBrainNote.mockResolvedValue({ queued: true, position: 2 })
    renderPanel()
    await screen.findByTestId('note-overview')
    await userEvent.click(screen.getByRole('button', { name: /re-check now/i }))
    expect(m.recheckBrainNote).toHaveBeenCalledWith('widgets', ID)
    const btn = await screen.findByRole('button', { name: /re-check queued/i })
    expect(btn).toBeDisabled()
    expect(await screen.findByTestId('note-recheck-banner')).toHaveTextContent('2nd in the librarian queue')
  })

  it('shows a note that already waits for a re-check', async () => {
    m.getBrainNote.mockResolvedValue(noteDetail({ note: mapNote({ id: ID, recheck_pending: true }) }))
    renderPanel()
    expect(await screen.findByTestId('note-recheck-banner')).toHaveTextContent('Queued for re-check')
    expect(screen.getByRole('button', { name: /re-check queued/i })).toBeDisabled()
  })
})
