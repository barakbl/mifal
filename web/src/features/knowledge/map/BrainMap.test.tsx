import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import { brainMap, mapNote } from '../testData'
import { BrainMapView } from './BrainMap'
import { buildGraph } from './graph'
import { derivedEdges } from './edges'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), getBrainMap: vi.fn(), putBrainMapPositions: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

function renderMap() {
  return renderApp(<BrainMapView view="map" onView={() => {}} />, { path: '/r/widgets/knowledge', route: '/r/:repo/knowledge' })
}

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue(makeList([makeRepo()]))
})

describe('Brain map states', () => {
  it('shows a loading state while the map loads', async () => {
    m.getBrainMap.mockReturnValue(new Promise(() => undefined))
    renderMap()
    expect(await screen.findByTestId('map-loading')).toHaveTextContent('Loading the brain map for widgets')
  })

  it('shows the error and retries', async () => {
    m.getBrainMap.mockRejectedValueOnce(new HttpError(500, 'boom', 'internal'))
    renderMap()
    expect(await screen.findByTestId('map-error')).toHaveTextContent('Could not load the brain map')
    m.getBrainMap.mockResolvedValue(brainMap([]))
    await userEvent.click(screen.getByRole('button', { name: /retry/i }))
    expect(await screen.findByTestId('map-empty')).toBeInTheDocument()
  })

  it('shows the empty card for a repo with no notes but the hub', async () => {
    m.getBrainMap.mockResolvedValue(brainMap([mapNote({ id: 'repos/acme/widgets/_hub', cluster: 'hub', is_hub: true })]))
    renderMap()
    expect(await screen.findByText('No notes yet')).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByTestId('map-legend')).not.toBeInTheDocument())
  })
})

describe('buildGraph', () => {
  const a = mapNote({ id: 'a', cluster: 'gotcha' })
  const b = mapNote({ id: 'b', cluster: 'convention' })

  it('makes one node per note plus a label per cluster, and arrows from the linking note', () => {
    const { nodes, edges } = buildGraph(brainMap([a, b], { links: [{ src: 'a', dst: 'b', broken: false }] }))
    expect(nodes.filter((n) => n.type === 'note')).toHaveLength(2)
    expect(nodes.filter((n) => n.type === 'cluster')).toHaveLength(2)
    expect(edges).toEqual([expect.objectContaining({ source: 'a', target: 'b' })])
  })

  it('leaves out broken, self, duplicate and out-of-scope links', () => {
    const links = [
      { src: 'a', dst: '?x', broken: true }, { src: 'a', dst: 'a', broken: false }, { src: 'a', dst: 'b', broken: false },
      { src: 'a', dst: 'b', broken: false }, { src: 'a', dst: 'zzz', broken: false },
    ]
    expect(buildGraph(brainMap([a, b], { links })).edges).toHaveLength(1)
  })

  it('puts a saved position on the box', () => {
    const { nodes } = buildGraph(brainMap([a], { positions: { a: { x: 5, y: 6 } } }))
    expect(nodes.find((n) => n.id === 'a')?.position).toEqual({ x: 5, y: 6 })
  })
})

describe('buildGraph edge kinds', () => {
  it('adds the derived edges with their kind and a stroke by weight', () => {
    const notes = [mapNote({ id: 'a' }), mapNote({ id: 'b' }), mapNote({ id: 'c' })]
    const map = brainMap(notes, { together: [{ a: 'a', b: 'b', weight: 4 }, { a: 'a', b: 'c', weight: 1 }] })
    const { edges } = buildGraph(map, derivedEdges(map, new Set(['link', 'together'])))
    const t = edges.filter((e) => (e.data as { kind: string }).kind === 'together')
    expect(t).toHaveLength(2)
    const stroke = (id: string) => (t.find((e) => e.target === id)?.data as { stroke: number }).stroke
    expect(stroke('b')).toBeGreaterThan(stroke('c'))
  })
})

describe('Brain map search, filters and edges', () => {
  const notes = [
    mapNote({ id: 'a', title: 'Port 8790 is taken', cluster: 'gotcha', opened: 0, cited: 0, inlined: 0, shown: 3, health: ['never'] }),
    mapNote({ id: 'b', title: 'Tests never touch the home', cluster: 'convention', opened: 4 }),
    mapNote({ id: 'hub', title: 'Hub', cluster: 'hub', is_hub: true }),
  ]
  beforeEach(() => {
    vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
    m.getBrainMap.mockResolvedValue(brainMap(notes))
  })
  afterEach(() => { vi.unstubAllGlobals() })

  it('lists the matches as you type and says when nothing matches', async () => {
    renderMap()
    const box = await screen.findByTestId('map-search')
    await userEvent.type(box, 'port')
    expect(await screen.findAllByTestId('map-search-item')).toHaveLength(1)
    expect(screen.getByTestId('map-search-count')).toHaveTextContent('1 match')
    await userEvent.clear(box)
    await userEvent.type(box, 'zzzz')
    expect(await screen.findByTestId('map-search-empty')).toHaveTextContent('No notes match “zzzz”')
    expect(screen.queryByRole('button', { name: 'Clear filters' })).not.toBeInTheDocument()
  })

  it('applies a health filter as a removable chip with the count', async () => {
    renderMap()
    await userEvent.click(await screen.findByTestId('map-filters'))
    await userEvent.click(await screen.findByRole('checkbox', { name: 'Never opened' }))
    const chips = await screen.findByTestId('map-filter-chips')
    expect(chips).toHaveTextContent('never opened')
    expect(chips).toHaveTextContent('Showing 1 of 2 notes')
    await userEvent.click(screen.getByRole('button', { name: 'Remove filter never opened' }))
    await waitFor(() => expect(screen.queryByTestId('map-filter-chips')).not.toBeInTheDocument())
  })

  it('toggles the derived edge kinds and keeps links on', async () => {
    renderMap()
    const group = await screen.findByRole('group', { name: 'Edges' })
    const together = within(group).getByRole('button', { name: /Used together/ })
    expect(together).toHaveAttribute('aria-pressed', 'false')
    await userEvent.click(together)
    expect(together).toHaveAttribute('aria-pressed', 'true')
    const links = within(group).getByRole('button', { name: /Links/ })
    await userEvent.click(links)
    expect(links).toHaveAttribute('aria-pressed', 'true')
    expect(links).toHaveAttribute('aria-disabled', 'true')
  })

  it('turns Whole brain on: asks for every repo and keeps the choice in the URL', async () => {
    renderMap()
    const sw = await screen.findByRole('switch', { name: 'Whole brain' })
    expect(sw).toHaveAttribute('aria-checked', 'false')
    m.getBrainMap.mockResolvedValue(brainMap(notes, { scope: 'whole' }))
    await userEvent.click(sw)
    await waitFor(() => expect(m.getBrainMap).toHaveBeenLastCalledWith('widgets', 'whole'))
    expect(await screen.findByRole('switch', { name: 'Whole brain' })).toHaveAttribute('aria-checked', 'true')
    await userEvent.click(screen.getByTestId('map-legend-button'))
    expect(await screen.findByTestId('map-legend')).toBeInTheDocument()
    expect(screen.getByText(/clusters · bigger box/)).toBeInTheDocument()
  })

  it('opens the legend from its button with the keyboard and closes it with Escape', async () => {
    renderMap()
    const button = await screen.findByTestId('map-legend-button')
    expect(screen.queryByTestId('map-legend')).not.toBeInTheDocument()
    button.focus()
    await userEvent.keyboard('{Enter}')
    expect(await screen.findByTestId('map-legend')).toBeInTheDocument()
    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByTestId('map-legend')).not.toBeInTheDocument())
  })
})
