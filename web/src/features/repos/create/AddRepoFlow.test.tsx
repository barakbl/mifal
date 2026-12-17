import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { FolderVerdict, RepoJob } from '@/lib/api/types'
import { AddRepoDialog, useAddRepoDialog } from '../AddRepoDialog'
import { renderApp, stubMatchMedia } from '../testUtils'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      completePath: vi.fn(), inspectPath: vi.fn(), listRepos: vi.fn(), browseFolder: vi.fn(), folderVerdict: vi.fn(),
      ghOwners: vi.fn(), ghNameCheck: vi.fn(), getGlobalSettings: vi.fn(), startRepoJob: vi.fn(), getRepoJob: vi.fn(),
      ghSearchRepos: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const HOME = '/Users/oren'
const verdict = (over: Partial<FolderVerdict> = {}): FolderVerdict => ({
  path: `${HOME}/dev/new-idea`, display: '~/dev/new-idea', verdict: 'empty', is_git: false, github: null, repo_id: null, repo_name: null, top: null, ...over,
})
const job = (state: RepoJob['state']): RepoJob => ({
  path: `${HOME}/dev/new-idea`, display: '~/dev/new-idea', kind: 'create', name: 'new-idea', owner: 'oren', visibility: 'private', state,
  started_at: '2026-12-18T14:02:00Z', repo_id: null,
  steps: [{ key: 'folder', label: 'Folder', detail: '~/dev/new-idea', status: 'done', seconds: 0.1, error: null, next: null },
    { key: 'push', label: 'Push', detail: 'origin main', status: state === 'failed' ? 'failed' : 'running', seconds: null, error: state === 'failed' ? 'denied' : null, next: null }],
})

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue({ repos: [], last_repo: null, running_total: 0, max_concurrent_total: 5 })
  m.completePath.mockResolvedValue({ prefix: '', entries: [] })
  m.browseFolder.mockResolvedValue({
    path: `${HOME}/dev`, display: '~/dev', parent: { path: HOME, display: '~' },
    breadcrumbs: [{ name: '~', path: HOME }, { name: 'dev', path: `${HOME}/dev` }],
    shortcuts: [{ label: 'Home', path: HOME, kind: 'home' }], entries: [], hidden_count: 0,
  })
  m.folderVerdict.mockResolvedValue(verdict())
  m.ghOwners.mockResolvedValue([{ login: 'oren', kind: 'user', name: 'Oren' }])
  m.ghNameCheck.mockResolvedValue({ valid: true, free: true })
  m.getGlobalSettings.mockResolvedValue({ add_repo_owner: 'oren', add_repo_visibility: 'private' })
  m.getRepoJob.mockResolvedValue(null)
  useAddRepoDialog.setState({ isOpen: true })
})

async function toVerdict() {
  renderApp(<AddRepoDialog />)
  await userEvent.click(await screen.findByTestId('add-repo-browse'))
  await screen.findByTestId('folder-verdict')
}

describe('Add repo dialog: create and clone', () => {
  it('empty folder → form → job started → progress; Back returns to the browser', async () => {
    m.startRepoJob.mockResolvedValue(job('running'))
    m.getRepoJob.mockResolvedValueOnce(null).mockResolvedValueOnce(null).mockResolvedValue(job('running'))
    await toVerdict()
    await userEvent.click(await screen.findByTestId('create-btn'))
    await screen.findByTestId('new-repo-form')
    await userEvent.click(screen.getByTestId('form-cancel'))
    expect(await screen.findByTestId('folder-verdict')).toBeInTheDocument()
    await userEvent.click(await screen.findByTestId('create-btn'))
    await screen.findByTestId('name-free')
    await userEvent.click(screen.getByTestId('form-next'))
    expect(m.startRepoJob).toHaveBeenCalledWith(expect.objectContaining({ kind: 'create', path: `${HOME}/dev/new-idea`, name: 'new-idea', owner: 'oren', visibility: 'private' }))
    expect(await screen.findByTestId('job-progress')).toBeInTheDocument()
  })

  it('a folder with a job in flight resumes at progress instead of the form (R34)', async () => {
    m.getRepoJob.mockResolvedValue(job('failed'))
    await toVerdict()
    await userEvent.click(await screen.findByTestId('create-btn'))
    expect(await screen.findByTestId('job-failed')).toBeInTheDocument()
    expect(screen.queryByTestId('new-repo-form')).not.toBeInTheDocument()
  })

  it('"Clone from GitHub instead" opens the clone step', async () => {
    m.ghSearchRepos.mockResolvedValue([])
    await toVerdict()
    await userEvent.click(await screen.findByTestId('clone-btn'))
    expect(await screen.findByTestId('clone-step')).toBeInTheDocument()
  })

  it('a files folder goes to review, not straight to the job', async () => {
    m.folderVerdict.mockResolvedValue(verdict({ verdict: 'files_no_git' }))
    m.reviewFolder = vi.fn().mockResolvedValue({ path: '', files: [] })
    await toVerdict()
    await userEvent.click(await screen.findByTestId('create-btn'))
    await screen.findByTestId('name-free')
    await userEvent.click(screen.getByTestId('form-next'))
    expect(m.startRepoJob).not.toHaveBeenCalled()
    expect(await screen.findByTestId('review-step')).toBeInTheDocument()
  })
})
