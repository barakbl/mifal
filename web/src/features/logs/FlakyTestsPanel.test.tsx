import { screen } from '@testing-library/react'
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
  test_id: 'tests/test_a.py::test_race', state: 'active', count: 2, first_seen: '2026-11-20T10:00:00Z', last_seen: '2026-11-26T10:00:00Z',
  quarantined_at: null, days_quarantined: null, overdue: false, fix_ticket: null, quarantine_passes: 0, occurrences: [], ...over,
})

function renderPanel() {
  return renderApp(<FlakyTestsPanel />, { path: '/r/widgets/logs', route: '/r/:repo/logs' })
}

describe('FlakyTestsPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    stubMatchMedia()
    m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
  })

  it('lists the registry with state, count, days in quarantine and the fix ticket', async () => {
    m.listFlakyTests.mockResolvedValue([
      row({ test_id: 'tests/test_b.py::test_old', state: 'quarantined', count: 5, days_quarantined: 9, overdue: true, fix_ticket: 41 }),
      row({}),
    ])
    renderPanel()
    const rows = await screen.findAllByTestId('flaky-row')
    expect(rows).toHaveLength(2)
    expect(rows[0]).toHaveTextContent('tests/test_b.py::test_old')
    expect(rows[0]).toHaveTextContent('quarantined')
    expect(rows[0]).toHaveTextContent('over 7 days')
    expect(rows[0]).toHaveTextContent('9 days')
    expect(rows[0]).toHaveTextContent('#41')
    expect(rows[1]).toHaveTextContent('flaky')
    expect(screen.getAllByRole('link', { name: '#41' })[0]).toHaveAttribute('href', '/r/widgets?issue=41')
    expect(rows[1]).toHaveTextContent('—')
    expect(screen.getAllByTestId('flaky-card')).toHaveLength(2) // the narrow-screen list carries the same rows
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
    expect(cards[0]).toHaveTextContent('seen in Local check, CI')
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
})
