import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import { brainMap, mapNote } from '../testData'
import { BrainMapView } from './BrainMap'
import { buildGraph } from './graph'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), getBrainMap: vi.fn(), putBrainMapPositions: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

function renderMap() {
  return renderApp(<BrainMapView />, { path: '/r/widgets/knowledge', route: '/r/:repo/knowledge' })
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

  it('dims the boxes and links that do not match the health filter, and leaves the hub', () => {
    const hub = mapNote({ id: 'hub', cluster: 'hub', is_hub: true })
    const stale = mapNote({ id: 's', health: ['stale'] })
    const fine = mapNote({ id: 'f', health: [] })
    const links = [{ src: 'hub', dst: 's', broken: false }, { src: 'f', dst: 'hub', broken: false }, { src: 'f', dst: 'f2', broken: false }]
    const f2 = mapNote({ id: 'f2' })
    const { nodes, edges } = buildGraph(brainMap([hub, stale, fine, f2], { links }), new Set(['stale']))
    const dimmed = Object.fromEntries(nodes.filter((n) => n.type === 'note').map((n) => [n.id, (n.data as { dimmed: boolean }).dimmed]))
    expect(dimmed).toEqual({ hub: false, s: false, f: true, f2: true })
    expect(Object.fromEntries(edges.map((e) => [e.id, (e.data as { dimmed: boolean }).dimmed]))).toEqual({ 'hub->s': false, 'f->hub': false, 'f->f2': true })
    expect(buildGraph(brainMap([stale, fine])).nodes.some((n) => n.type === 'note' && (n.data as { dimmed: boolean }).dimmed)).toBe(false)
  })
})
