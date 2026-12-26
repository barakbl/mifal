import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import DashboardPage from './DashboardPage'
import { makeDashboard, makeLane, makeShortRunLanes, makeStage } from './fixtures'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getDashboard: vi.fn(), listRepos: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue(makeList([makeRepo()]))
})

const open = () => renderApp(<DashboardPage />, { path: '/dashboard', route: '/dashboard' })

describe('merge stages on a touch screen', () => {
  it('is one button for the whole bar, and the steps only colour it', async () => {
    window.matchMedia = ((q: string) => ({
      matches: q === '(pointer: coarse)', media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {},
    })) as unknown as typeof window.matchMedia
    m.getDashboard.mockResolvedValue(makeDashboard({ lanes: [makeLane({ stages: [makeStage({ run_seq: 1 })] })] }))
    const { router } = open()
    const bar = await screen.findByTestId('stage-bar')
    expect(within(bar).getAllByRole('button')).toHaveLength(1)
    expect(bar.className).toContain('h-11')
    expect(bar.className).toContain('min-w-11')
    expect(within(bar).getAllByTestId('stage-step').length).toBeGreaterThan(1)
    await userEvent.click(within(bar).getByTestId('stage-open'))
    expect(router.state.location.hash).toBe('#merge')
  })

  const touch = () => {
    window.matchMedia = ((q: string) => ({
      matches: q === '(pointer: coarse)', media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {},
    })) as unknown as typeof window.matchMedia
  }
  // jsdom does not apply the 44 px minimum of index.css, so the drawn width is the larger of the two
  const drawn = (el: HTMLElement) => ({ left: parseFloat(el.style.left), right: parseFloat(el.style.left) + Math.max(44, parseFloat(el.style.width)) })

  it('starts after the run bar before it, so the two touch targets never overlap', async () => {
    touch()
    m.getDashboard.mockResolvedValue(makeDashboard({ lanes: [makeLane({ stages: [makeStage({ run_seq: 1 })] })] }))
    open()
    const bar = await screen.findByTestId('stage-bar')
    const right = Math.max(...screen.getAllByTestId('run-bar').map((r) => drawn(r).right))
    expect(drawn(bar).left).toBeGreaterThanOrEqual(right)
  })

  it('a run shorter than 44 px and the merge after it do not overlap in any lane', async () => {
    touch()
    m.getDashboard.mockResolvedValue(makeDashboard({ lanes: makeShortRunLanes(Date.now()), total_lanes: 2 }))
    open()
    await screen.findAllByTestId('stage-bar')
    for (const lane of screen.getAllByTestId('lane')) {
      const boxes = [...within(lane).queryAllByTestId('run-bar'), ...within(lane).queryAllByTestId('stage-bar')].map(drawn).sort((a, b) => a.left - b.left)
      expect(boxes.length).toBeGreaterThan(1)
      for (let i = 1; i < boxes.length; i++) expect(boxes[i].left).toBeGreaterThanOrEqual(boxes[i - 1].right)
    }
  })
})

describe('merge stages on the timeline', () => {
  it('draws each stage after the run with its steps, and the tooltip shows the step, its duration and detail', async () => {
    const failed = makeStage({
      n: 2, status: 'failed', run_seq: 1,
      steps: [
        { name: 'Rebase', status: 'succeeded', detail: 'Rebased onto main.', started_at: new Date(Date.now() - 3_600_000).toISOString(), finished_at: new Date(Date.now() - 3_540_000).toISOString() },
        { name: 'Tests', status: 'failed', detail: '`pytest` exited with 1', started_at: new Date(Date.now() - 3_540_000).toISOString(), finished_at: new Date(Date.now() - 3_400_000).toISOString() },
      ],
      started_at: new Date(Date.now() - 3_600_000).toISOString(), finished_at: new Date(Date.now() - 3_400_000).toISOString(),
    })
    m.getDashboard.mockResolvedValue(makeDashboard({ lanes: [makeLane({ stages: [makeStage(), failed] })] }))
    open()
    const bars = await screen.findAllByTestId('stage-bar')
    expect(bars.map((b) => b.getAttribute('data-status'))).toEqual(['succeeded', 'failed'])
    const names = within(bars[0]).getAllByTestId('stage-step').map((s) => s.getAttribute('data-step'))
    expect(names).toEqual(['Rebase', 'Resolve conflict (Coder)', 'Tests', 'Push', 'Checks', 'Merge'])

    await userEvent.hover(within(bars[1]).getByRole('button', { name: /Tests, failed/ }))
    const card = await screen.findByTestId('stage-card')
    expect(card).toHaveTextContent('Tests · failed')
    expect(card).toHaveTextContent('Reason')
    expect(card).toHaveTextContent('`pytest` exited with 1')
    expect(card).toHaveTextContent('2m20s')
  })

  it('a running stage counts as running and pulses; clicking a segment opens the merge section of its run', async () => {
    const running = makeStage({
      status: 'running', finished_at: null, run_seq: 1,
      steps: [{ name: 'Checks', status: 'running', detail: 'Waiting', started_at: new Date(Date.now() - 600_000).toISOString(), finished_at: null }],
      started_at: new Date(Date.now() - 600_000).toISOString(),
    })
    m.getDashboard.mockResolvedValue(makeDashboard({ lanes: [makeLane({ running: true, stages: [running] })] }))
    const { router } = open()
    const bar = await screen.findByTestId('stage-bar')
    expect(bar).toHaveAttribute('data-status', 'running')
    expect(bar.className).toContain('animate-pulse')
    await userEvent.click(within(bar).getByTestId('stage-step'))
    expect(router.state.location.pathname).toMatch(/\/runs\/12\/1$/)
    expect(router.state.location.hash).toBe('#merge')
  })
})
