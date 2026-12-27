import { fireEvent, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { FlakyTest } from '@/lib/api/types'
import { FlakyTestsPanel } from './FlakyTestsPanel'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), listFlakyTests: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const row = (over: Partial<FlakyTest>): FlakyTest => ({
  test_id: 'tests/test_a.py::test_race', state: 'active', count: 2, runs: 2, load_runs: 0, first_seen: '2026-11-20T10:00:00Z', last_seen: '2026-11-26T10:00:00Z',
  quarantined_at: null, days_quarantined: null, overdue: false, fix_ticket: null, quarantine_passes: 0, occurrences: [], ...over,
})

function renderPanel(hash = '') {
  return renderApp(<FlakyTestsPanel />, { path: `/r/widgets/logs${hash}`, route: '/r/:repo/logs' })
}

describe('FlakyTestsPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    stubMatchMedia()
    m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
  })

  it('has the id the board banners link to and focuses its heading when the link has the hash', async () => {
    m.listFlakyTests.mockResolvedValue([row({})])
    const scroll = vi.fn()
    window.HTMLElement.prototype.scrollIntoView = scroll
    renderPanel('#flaky-tests')
    const panel = await screen.findByTestId('flaky-panel')
    expect(panel).toHaveAttribute('id', 'flaky-tests')
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Flaky tests' })).toHaveFocus())
    expect(scroll).toHaveBeenCalled()
  })

  it('does not take focus without the hash', async () => {
    m.listFlakyTests.mockResolvedValue([row({})])
    renderPanel()
    await screen.findByTestId('flaky-panel')
    expect(screen.getByRole('heading', { name: 'Flaky tests' })).not.toHaveFocus()
  })

  it('lists the registry with state, count, days in quarantine and the fix ticket', async () => {
    m.listFlakyTests.mockResolvedValue([
      row({ test_id: 'tests/test_b.py::test_old', state: 'quarantined', count: 5, days_quarantined: 9, overdue: true, fix_ticket: 41 }),
      row({}),
    ])
    renderPanel()
    const active = await screen.findAllByTestId('flaky-row')
    expect(active).toHaveLength(1) // Active is the default
    expect(active[0]).toHaveTextContent('active')
    expect(active[0]).toHaveTextContent('—')
    expect(screen.getAllByTestId('flaky-card')).toHaveLength(1) // the narrow-screen list carries the same rows
    fireEvent.click(screen.getByTestId('flaky-tab-quarantined'))
    const rows = await screen.findAllByTestId('flaky-row')
    expect(rows).toHaveLength(1)
    expect(rows[0]).toHaveTextContent('tests/test_b.py::test_old')
    expect(rows[0]).toHaveTextContent('quarantined')
    expect(rows[0]).toHaveTextContent('over 7 days')
    expect(rows[0]).toHaveTextContent('9 days')
    expect(rows[0]).toHaveTextContent('#41')
    expect(screen.getAllByRole('link', { name: '#41' })[0]).toHaveAttribute('href', '/r/widgets?issue=41')
  })

  it('says Seen in N runs, with the runs seen under load, and lists the occurrences', async () => {
    m.listFlakyTests.mockResolvedValue([row({ runs: 2, load_runs: 1, occurrences: [
      { pr: null, head: 'abc', run_url: '', date: '2026-11-26T10:00:00Z', source: 'check', both_attempts_failed: false, run: '5/1', step: '04-run-tests', excerpt: '', load: true },
    ] })])
    renderPanel()
    const r = (await screen.findAllByTestId('flaky-row'))[0]
    expect(screen.getByTestId('flaky-runs')).toHaveTextContent('Seen in 2 runs (1 under load)')
    expect(r).toHaveTextContent('run 5/1')
    expect(r).toHaveTextContent('under load')
  })

  it('opens on Active, counts every state and filters by the chosen one', async () => {
    const occ = { pr: null, head: 'abc', run_url: '', date: '2026-11-26T10:00:00Z', source: 'base', both_attempts_failed: false }
    m.listFlakyTests.mockResolvedValue([
      row({ test_id: 'a1' }), row({ test_id: 'a2' }),
      row({ test_id: 'q1', state: 'quarantined', days_quarantined: 1 }),
      row({ test_id: 'd1', state: 'dormant', last_seen: '2026-11-10T10:00:00Z', occurrences: [occ] }),
      row({ test_id: 'f1', state: 'fixed' }), row({ test_id: 'f2', state: 'fixed' }), row({ test_id: 'f3', state: 'fixed' }),
    ])
    renderPanel()
    expect(await screen.findAllByTestId('flaky-row')).toHaveLength(2)
    expect(screen.getByTestId('flaky-tab-active')).toHaveTextContent('Active (2)')
    expect(screen.getByTestId('flaky-tab-quarantined')).toHaveTextContent('Quarantined (1)')
    expect(screen.getByTestId('flaky-tab-dormant')).toHaveTextContent('Dormant (1)')
    expect(screen.getByTestId('flaky-tab-fixed')).toHaveTextContent('Fixed (3)')
    expect(screen.getByTestId('flaky-tab-active')).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(screen.getByTestId('flaky-tab-dormant'))
    const dormant = await screen.findAllByTestId('flaky-row')
    expect(dormant).toHaveLength(1)
    expect(dormant[0]).toHaveTextContent('d1')
    expect(dormant[0]).toHaveTextContent('not seen since')
    expect(dormant[0]).toHaveClass('opacity-60')
    expect(dormant[0]).toHaveTextContent('Base run')
    expect(screen.queryByTestId('flaky-last-source')).toBeNull()
    fireEvent.click(screen.getByTestId('flaky-tab-fixed'))
    expect(await screen.findAllByTestId('flaky-row')).toHaveLength(3)
  })

  it('says so when the chosen state is empty but the registry is not', async () => {
    m.listFlakyTests.mockResolvedValue([row({ state: 'fixed' })])
    renderPanel()
    expect(await screen.findByTestId('flaky-empty')).toHaveTextContent('No active flaky tests')
    expect(screen.queryAllByTestId('flaky-row')).toHaveLength(0)
    fireEvent.click(screen.getByTestId('flaky-tab-fixed'))
    expect(await screen.findAllByTestId('flaky-row')).toHaveLength(1)
  })

  it('shows the failure text kept for a retried test and labels the nightly hunt', async () => {
    const occ = { pr: null, head: 'abc', run_url: '', date: '2026-11-26T10:00:00Z', source: 'nightly', both_attempts_failed: true, excerpt: 'assert 1 == 2' }
    m.listFlakyTests.mockResolvedValue([row({ occurrences: [occ] })])
    renderPanel()
    const rows = await screen.findAllByTestId('flaky-row')
    expect(rows[0]).toHaveTextContent('Nightly')
    expect(rows[0]).toHaveTextContent('assert 1 == 2')
  })

  it('shows where the occurrences came from: CI, a local check or a repair', async () => {
    const occ = (source: string) => ({ pr: null, head: 'abc', run_url: '', date: '2026-11-26T10:00:00Z', source, both_attempts_failed: false })
    m.listFlakyTests.mockResolvedValue([
      row({ test_id: 'tests/test_c.py::a', occurrences: [occ('check'), occ('retry')] }),
      row({ test_id: 'tests/test_c.py::b', occurrences: [occ('repair')] }),
      row({ test_id: 'tests/test_c.py::c', occurrences: [occ('quarantine-job')] }),
    ])
    renderPanel()
    const rows = await screen.findAllByTestId('flaky-row')
    expect(rows[0]).toHaveTextContent('Local check, CI')
    expect(rows[1]).toHaveTextContent('Repair')
    expect(rows[2]).toHaveTextContent('CI')
    const cards = screen.getAllByTestId('flaky-card')
    expect(cards[0]).toHaveTextContent('seen in Local check, CI (latest: Local check)')
    expect(cards[1]).toHaveTextContent('seen in Repair')
  })

  it('renders nothing while the registry is empty', async () => {
    m.listFlakyTests.mockResolvedValue([])
    renderPanel()
    await vi.waitFor(() => expect(m.listFlakyTests).toHaveBeenCalled())
    expect(screen.queryByTestId('flaky-panel')).toBeNull()
  })

  it('shows an error when the registry cannot be loaded', async () => {
    m.listFlakyTests.mockRejectedValue(new Error('down'))
    renderPanel()
    expect(await screen.findByTestId('flaky-error')).toBeInTheDocument()
  })

  it('shows a skeleton while loading, then the panel', async () => {
    let resolve: (v: FlakyTest[]) => void = () => {}
    m.listFlakyTests.mockReturnValue(new Promise<FlakyTest[]>((r) => { resolve = r }))
    renderPanel()
    expect(await screen.findByTestId('flaky-skeleton')).toHaveAttribute('aria-busy', 'true')
    resolve([row({})])
    expect(await screen.findByTestId('flaky-panel')).toBeInTheDocument()
    expect(screen.queryByTestId('flaky-skeleton')).toBeNull()
  })

  it('leaves no skeleton behind when the registry is empty', async () => {
    m.listFlakyTests.mockResolvedValue([])
    renderPanel()
    await vi.waitFor(() => expect(screen.queryByTestId('flaky-skeleton')).toBeNull())
  })

  it('announces the empty state as a status', async () => {
    m.listFlakyTests.mockResolvedValue([row({ state: 'fixed' })])
    renderPanel()
    expect(await screen.findByRole('status')).toHaveTextContent('No active flaky tests')
  })

  it('says the 7-day window on the card, also for a run count of zero', async () => {
    m.listFlakyTests.mockResolvedValue([row({ runs: 0, load_runs: 1 }), row({ test_id: 'tests/test_b.py::b', runs: 2 })])
    renderPanel()
    const cards = await screen.findAllByTestId('flaky-card')
    expect(cards[0]).toHaveTextContent('Not seen in a run in the last 7 days (1 under load)')
    expect(cards[1]).toHaveTextContent('Seen in 2 runs in the last 7 days')
  })

  it('names the source and date of the failure text', async () => {
    const occ = (source: string, date: string, excerpt: string) => ({ pr: null, head: 'abc', run_url: '', date, source, both_attempts_failed: false, excerpt })
    m.listFlakyTests.mockResolvedValue([row({ occurrences: [occ('check', '2026-11-27T10:00:00Z', ''), occ('nightly', '2026-11-26T10:00:00Z', 'boom')] })])
    renderPanel()
    const rows = await screen.findAllByTestId('flaky-row')
    const summary = rows[0].querySelector('[data-testid="flaky-excerpt"] summary')
    expect(summary).toHaveTextContent(/Failure text · Nightly · Nov 26/)
  })

  it('shows an unproven fix in its own tab, with the earlier attempt linked and the seed of an occurrence', async () => {
    m.listFlakyTests.mockResolvedValue([
      row({ test_id: 'tests/test_u.py::test_unproven', state: 'unproven', fix_ticket: 51, fixed_at: '2026-12-26T10:00:00Z',
        occurrences: [{ pr: null, head: 'abc', run_url: '', date: '2026-12-25T02:00:00Z', source: 'nightly', both_attempts_failed: false, seed: 17 }] }),
      row({ test_id: 'tests/test_r.py::test_again', prior_ticket: 40 }),
    ])
    renderPanel()
    expect(await screen.findByTestId('flaky-tab-unproven')).toHaveTextContent('Fix not proven (1)')
    expect((await screen.findAllByTestId('flaky-prior'))[0]).toHaveTextContent('earlier attempt (not proven): #40')
    fireEvent.click(screen.getByTestId('flaky-tab-unproven'))
    const rows = await screen.findAllByTestId('flaky-row')
    expect(rows).toHaveLength(1)
    expect(rows[0]).toHaveTextContent('fix not proven')
    expect(rows[0]).toHaveTextContent('seed 17 (MIFAL_TEST_SEED=17)')
  })

  it('shows the cause in the row and in the card, "Last cause" on a test that is not fixed', async () => {
    m.listFlakyTests.mockResolvedValue([
      row({ test_id: 'tests/test_a.py::fixed_one', state: 'fixed', cause: 'Two runs raced to the same step.' }),
      row({ test_id: 'tests/test_a.py::again', state: 'active', cause: 'A random pick was unlucky.' }),
    ])
    renderPanel()
    const rows = await screen.findAllByTestId('flaky-row')
    expect(rows[0]).toHaveTextContent('Last cause: A random pick was unlucky.')
    expect(screen.getAllByTestId('flaky-card')[0]).toHaveTextContent('Last cause: A random pick was unlucky.')
    fireEvent.click(screen.getByTestId('flaky-tab-fixed'))
    const fixed = await screen.findAllByTestId('flaky-row')
    expect(fixed[0]).toHaveTextContent('Cause: Two runs raced to the same step.')
    expect(screen.getAllByTestId('flaky-card')[0]).toHaveTextContent('Cause: Two runs raced to the same step.')
  })

  it('shows no cause when it is empty or missing', async () => {
    m.listFlakyTests.mockResolvedValue([row({ cause: '' }), row({ test_id: 'tests/test_b.py::b' })])
    renderPanel()
    await screen.findAllByTestId('flaky-row')
    expect(screen.queryByTestId('flaky-cause')).toBeNull()
  })
})
