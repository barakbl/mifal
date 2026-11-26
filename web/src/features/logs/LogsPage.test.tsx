import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { LogEntry } from '@/lib/api/types'
import LogsPage from './LogsPage'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), getLogs: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const e = (message: string, level = 'INFO', exc?: string): LogEntry => ({ ts: '2026-01-02T03:04:05.000+00:00', level, logger: 'mifal.runtime', message, repo: 'widgets', exc })

function renderPage() {
  return renderApp(<LogsPage />, { path: '/r/widgets/logs', route: '/r/:repo/logs' })
}

describe('LogsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    stubMatchMedia()
    m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
  })

  it('renders rows with level and an expandable traceback', async () => {
    m.getLogs.mockResolvedValue({ entries: [e('sync done'), e('boom', 'ERROR', 'Traceback: ValueError')], truncated: false })
    renderPage()
    expect(await screen.findAllByTestId('log-row')).toHaveLength(2)
    expect(screen.getByText('sync done')).toBeInTheDocument()
    expect(screen.getByText('ERROR')).toBeInTheDocument()
    expect(screen.getByText('Traceback: ValueError')).toBeInTheDocument()
  })

  it('passes the level and search to the API', async () => {
    m.getLogs.mockResolvedValue({ entries: [e('x')], truncated: false })
    renderPage()
    await screen.findAllByTestId('log-row')
    await userEvent.selectOptions(screen.getByTestId('logs-level'), 'ERROR')
    await waitFor(() => expect(m.getLogs).toHaveBeenLastCalledWith('widgets', { level: 'ERROR', q: undefined }))
    await userEvent.type(screen.getByTestId('logs-search'), 'abc')
    await waitFor(() => expect(m.getLogs).toHaveBeenLastCalledWith('widgets', { level: 'ERROR', q: 'abc' }))
  })

  it('shows the empty state', async () => {
    m.getLogs.mockResolvedValue({ entries: [], truncated: false })
    renderPage()
    expect(await screen.findByTestId('logs-empty')).toHaveTextContent('No logs yet')
  })

  it('shows the error state', async () => {
    m.getLogs.mockRejectedValue(new Error('server down'))
    renderPage()
    expect(await screen.findByTestId('logs-error')).toHaveTextContent('server down')
  })

  it('shows entry ids and refs, and filters by id', async () => {
    m.getLogs.mockResolvedValue({ entries: [{ ...e('step done'), id: 'aaaaaaaaaaaa', refs: ['ev:bbbbbbbbbbbb'] }], truncated: false })
    renderPage()
    expect(await screen.findByTestId('log-id')).toHaveTextContent('log:aaaaaaaaaaaa')
    await userEvent.click(screen.getByTestId('log-ref'))
    await waitFor(() => expect(m.getLogs).toHaveBeenLastCalledWith('widgets', expect.objectContaining({ id: 'bbbbbbbbbbbb' })))
    expect(await screen.findByTestId('logs-id-filter')).toBeInTheDocument()
  })
})
