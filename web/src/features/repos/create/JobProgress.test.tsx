import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { RepoJob, RepoJobStep } from '@/lib/api/types'
import { renderApp } from '../testUtils'
import { JobProgress } from './JobProgress'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getRepoJob: vi.fn(), retryRepoJob: vi.fn() } }
})
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const PATH = '/Users/orenk/dev/new-idea'
const KEYS = ['folder', 'git_init', 'starter', 'gh_create', 'commit', 'push', 'add'] as const
function job(statuses: RepoJobStep['status'][], over: Partial<RepoJob> = {}): RepoJob {
  const state = statuses.includes('failed') ? 'failed' : statuses.every((s) => s === 'done') ? 'done' : 'running'
  return {
    path: PATH, display: '~/dev/new-idea', kind: 'create', name: 'new-idea', owner: 'orenk', visibility: 'private', state,
    started_at: '2026-12-18T14:02:00Z', repo_id: state === 'done' ? 'new-idea' : null,
    steps: KEYS.map((key, i) => ({
      key, label: key, detail: `detail ${key}`, status: statuses[i] ?? 'pending', seconds: statuses[i] === 'done' ? 0.2 : null,
      error: statuses[i] === 'failed' ? "remote: Permission denied for '/Users/orenk/.ssh/id'" : null,
      next: statuses[i] === 'failed' ? 'Run gh auth refresh -s repo, then Retry from here.' : null,
    })),
    ...over,
  }
}
const D = 'done', R = 'running', F = 'failed'

beforeEach(() => vi.resetAllMocks())

describe('JobProgress', () => {
  it('shows the steps with their status (R32)', async () => {
    m.getRepoJob.mockResolvedValue(job([D, D, R]))
    renderApp(<JobProgress path={PATH} onNavigate={vi.fn()} pollMs={1_000_000} />)
    expect(await screen.findByTestId('job-progress')).toHaveAttribute('data-state', 'running')
    expect(screen.getByTestId('step-folder')).toHaveAttribute('data-status', 'done')
    expect(screen.getByTestId('step-starter')).toHaveAttribute('data-status', 'running')
    expect(screen.getByTestId('step-push')).toHaveAttribute('data-status', 'pending')
    expect(screen.queryByTestId('retry-btn')).not.toBeInTheDocument()
  })

  it('a failed step shows its error without the home path and retries from there (R33)', async () => {
    m.getRepoJob.mockResolvedValue(job([D, D, D, D, D, F]))
    m.retryRepoJob.mockResolvedValue(job([D, D, D, D, D, R]))
    renderApp(<JobProgress path={PATH} onNavigate={vi.fn()} pollMs={1_000_000} />)
    expect(await screen.findByTestId('job-failed')).toHaveTextContent('push failed. Nothing was deleted')
    expect(screen.getByTestId('step-error')).not.toHaveTextContent('/Users')
    await userEvent.click(screen.getByTestId('retry-btn'))
    expect(m.retryRepoJob).toHaveBeenCalledWith(PATH)
    await waitFor(() => expect(screen.getByTestId('step-push')).toHaveAttribute('data-status', 'running'))
    expect(screen.queryByTestId('retry-btn')).not.toBeInTheDocument()
  })

  it('a reopened job says it carries on (R34)', async () => {
    m.getRepoJob.mockResolvedValue(job([D, D, D, D, D, R]))
    renderApp(<JobProgress path={PATH} resumed onNavigate={vi.fn()} pollMs={1_000_000} />)
    expect(await screen.findByTestId('job-resumed')).toHaveTextContent('carries on from push')
  })

  it('done: links to the repo and tells the caller (R35)', async () => {
    m.getRepoJob.mockResolvedValue(job([D, D, D, D, D, D, D]))
    const onDone = vi.fn()
    renderApp(<JobProgress path={PATH} onNavigate={vi.fn()} onDone={onDone} />)
    expect(await screen.findByTestId('done-card')).toHaveTextContent('Added to mifal as ‘new-idea’')
    expect(screen.getByTestId('open-repo')).toHaveAttribute('href', '/r/new-idea')
    await waitFor(() => expect(onDone).toHaveBeenCalledWith('new-idea'))
    expect(onDone).toHaveBeenCalledTimes(1)
  })

  it('a missing job is said plainly', async () => {
    m.getRepoJob.mockResolvedValue(null)
    renderApp(<JobProgress path={PATH} onNavigate={vi.fn()} />)
    expect(await screen.findByTestId('job-missing')).toBeInTheDocument()
  })
})
