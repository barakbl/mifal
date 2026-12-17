import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { AddJob, AddJobStep } from '@/lib/api/types'
import { applyServerEvent } from '@/lib/api/events'
import { renderApp } from '../testUtils'
import { JobProgress } from './JobProgress'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getAddJobFor: vi.fn(), retryAddJob: vi.fn() } }
})
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const PATH = '/Users/orenk/dev/new-idea'
const IDS = ['folder', 'git_init', 'starter_files', 'gh_repo_create', 'commit', 'push', 'add'] as const
function job(statuses: AddJobStep['status'][], over: Partial<AddJob> = {}): AddJob {
  const status = statuses.includes('failed') ? 'failed' : statuses.length === IDS.length && statuses.every((s) => s === 'done') ? 'done' : 'running'
  return {
    id: 'job1', kind: 'create', folder: PATH, display: '~/dev/new-idea', github: 'orenk/new-idea', visibility: 'private', status,
    repo_id: status === 'done' ? 'new-idea' : null, failed_step: IDS[statuses.indexOf('failed')] ?? null,
    error: status === 'failed' ? "remote: Permission denied for '/Users/orenk/.ssh/id'" : null, updated_at: '2026-12-18T14:02:00Z',
    steps: IDS.map((id, i) => ({
      id, status: statuses[i] ?? 'pending',
      error: statuses[i] === 'failed' ? "remote: Permission denied for '/Users/orenk/.ssh/id'" : null,
    })),
    ...over,
  }
}
const D = 'done', R = 'running', F = 'failed'

beforeEach(() => vi.resetAllMocks())

describe('JobProgress', () => {
  it('shows the steps with their status (R32)', async () => {
    m.getAddJobFor.mockResolvedValue(job([D, D, R]))
    renderApp(<JobProgress path={PATH} onNavigate={vi.fn()} pollMs={1_000_000} />)
    expect(await screen.findByTestId('job-progress')).toHaveAttribute('data-state', 'running')
    expect(screen.getByTestId('step-folder')).toHaveAttribute('data-status', 'done')
    expect(screen.getByTestId('step-starter_files')).toHaveAttribute('data-status', 'running')
    expect(screen.getByTestId('step-push')).toHaveAttribute('data-status', 'pending')
    expect(screen.queryByTestId('retry-btn')).not.toBeInTheDocument()
  })

  it('a failed step shows its error without the home path and retries from there (R33)', async () => {
    m.getAddJobFor.mockResolvedValue(job([D, D, D, D, D, F]))
    m.retryAddJob.mockResolvedValue(job([D, D, D, D, D, R]))
    renderApp(<JobProgress path={PATH} onNavigate={vi.fn()} pollMs={1_000_000} />)
    expect(await screen.findByTestId('job-failed')).toHaveTextContent('Push to GitHub failed. Nothing was deleted')
    expect(screen.getByTestId('step-error')).not.toHaveTextContent('/Users')
    await userEvent.click(screen.getByTestId('retry-btn'))
    expect(m.retryAddJob).toHaveBeenCalledWith('job1')
    await waitFor(() => expect(screen.getByTestId('step-push')).toHaveAttribute('data-status', 'running'))
    expect(screen.queryByTestId('retry-btn')).not.toBeInTheDocument()
  })

  it('a reopened job says it carries on (R34)', async () => {
    m.getAddJobFor.mockResolvedValue(job([D, D, D, D, D, R]))
    renderApp(<JobProgress path={PATH} resumed onNavigate={vi.fn()} pollMs={1_000_000} />)
    expect(await screen.findByTestId('job-resumed')).toHaveTextContent('carries on from Push to GitHub')
  })

  it('done: links to the repo and tells the caller (R35)', async () => {
    m.getAddJobFor.mockResolvedValue(job([D, D, D, D, D, D, D]))
    const onDone = vi.fn()
    renderApp(<JobProgress path={PATH} onNavigate={vi.fn()} onDone={onDone} />)
    expect(await screen.findByTestId('done-card')).toHaveTextContent('Added to mifal as ‘new-idea’')
    expect(screen.getByTestId('open-repo')).toHaveAttribute('href', '/r/new-idea')
    await waitFor(() => expect(onDone).toHaveBeenCalledWith('new-idea'))
    expect(onDone).toHaveBeenCalledTimes(1)
  })

  it('done: "What are you building?" only for a new empty project (R36)', async () => {
    const user = userEvent.setup()
    m.getAddJobFor.mockResolvedValue(job([D, D, D, D, D, D, D]))
    const onKickoff = vi.fn()
    const { unmount } = renderApp(<JobProgress path={PATH} onNavigate={vi.fn()} onKickoff={onKickoff} />)
    await user.click(await screen.findByTestId('kickoff-btn'))
    expect(onKickoff).toHaveBeenCalledWith('new-idea', 'new-idea')
    expect(screen.getByTestId('open-repo')).toBeInTheDocument()
    unmount()
    m.getAddJobFor.mockResolvedValue(job([D, D, D, D, D, D, D], { kind: 'clone' }))
    renderApp(<JobProgress path={PATH} onNavigate={vi.fn()} onKickoff={onKickoff} />)
    await screen.findByTestId('done-card')
    expect(screen.queryByTestId('kickoff-btn')).not.toBeInTheDocument()
  })

  it('an interrupted job (mifal stopped) offers Retry, resuming at the first step not done', async () => {
    m.getAddJobFor.mockResolvedValue(job([D, D, D, D, R], { status: 'interrupted' }))
    renderApp(<JobProgress path={PATH} onNavigate={vi.fn()} pollMs={1_000_000} />)
    expect(await screen.findByTestId('job-interrupted')).toHaveTextContent('carries on from Commit the files')
    expect(screen.getByTestId('retry-btn')).toBeEnabled()
  })

  it('follows the add_job bus event without a refetch', async () => {
    m.getAddJobFor.mockResolvedValue(job([D, D, R]))
    const { qc } = renderApp(<JobProgress path={PATH} onNavigate={vi.fn()} pollMs={1_000_000} />)
    await screen.findByTestId('job-progress')
    act(() => applyServerEvent(qc, { type: 'add_job', job: job([D, D, D, F]) }))
    expect(await screen.findByTestId('job-failed')).toBeInTheDocument()
    expect(m.getAddJobFor).toHaveBeenCalledTimes(1)
  })

  it('a missing job is said plainly', async () => {
    m.getAddJobFor.mockResolvedValue(null)
    renderApp(<JobProgress path={PATH} onNavigate={vi.fn()} />)
    expect(await screen.findByTestId('job-missing')).toBeInTheDocument()
  })
})
