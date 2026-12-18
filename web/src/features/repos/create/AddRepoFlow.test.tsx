import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { AddJob, FolderVerdict } from '@/lib/api/types'
import { AddRepoDialog, useAddRepoDialog } from '../AddRepoDialog'
import { renderApp, stubMatchMedia } from '../testUtils'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      completePath: vi.fn(), inspectPath: vi.fn(), listRepos: vi.fn(), browseFolder: vi.fn(), folderVerdict: vi.fn(),
      ghOwners: vi.fn(), ghNameFree: vi.fn(), addOptions: vi.fn(), startAddJob: vi.fn(), getAddJobFor: vi.fn(),
      ghSearchRepos: vi.fn(), reviewFolder: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const HOME = '/Users/oren'
const verdict = (over: Partial<FolderVerdict> = {}): FolderVerdict => ({
  path: `${HOME}/dev/new-idea`, display: '~/dev/new-idea', verdict: 'empty', is_git: false, github: null, repo_id: null, repo_name: null, top: null, ...over,
})
const job = (status: AddJob['status']): AddJob => ({
  id: 'job1', kind: 'create', folder: `${HOME}/dev/new-idea`, display: '~/dev/new-idea', github: 'oren/new-idea', visibility: 'private', status,
  repo_id: null, failed_step: status === 'failed' ? 'push' : null, error: status === 'failed' ? 'denied' : null, updated_at: '2026-12-18T14:02:00Z',
  steps: [{ id: 'folder', status: 'done', error: null }, { id: 'push', status: status === 'failed' ? 'failed' : 'running', error: status === 'failed' ? 'denied' : null }],
})

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia(true) // the phone layout: the form and the single-list browser
  m.listRepos.mockResolvedValue({ repos: [], last_repo: null, running_total: 0, max_concurrent_total: 5 })
  m.completePath.mockResolvedValue({ prefix: '', entries: [] })
  m.browseFolder.mockResolvedValue({
    path: `${HOME}/dev`, display: '~/dev', parent: { path: HOME, display: '~' },
    breadcrumbs: [{ name: '~', path: HOME }, { name: 'dev', path: `${HOME}/dev` }],
    shortcuts: [{ label: 'Home', path: HOME, kind: 'home' }], entries: [], hidden_count: 0,
  })
  m.folderVerdict.mockResolvedValue(verdict())
  m.ghOwners.mockResolvedValue({ user: 'oren', owners: ['oren'] })
  m.ghNameFree.mockResolvedValue({ owner: 'oren', name: 'new-idea', free: true })
  m.addOptions.mockResolvedValue({ design_available: false, owner: 'oren', visibility: 'private', parent: '' })
  m.getAddJobFor.mockResolvedValue(null)
  useAddRepoDialog.setState({ isOpen: true })
})

async function toVerdict() {
  renderApp(<AddRepoDialog />)
  await userEvent.click(await screen.findByTestId('add-repo-browse'))
  await screen.findByTestId('folder-verdict')
}

describe('Add repo dialog: create and clone', () => {
  it('empty folder → form → job started → progress; Back returns to the browser', async () => {
    m.startAddJob.mockResolvedValue(job('running'))
    m.getAddJobFor.mockResolvedValueOnce(null).mockResolvedValueOnce(null).mockResolvedValue(job('running'))
    await toVerdict()
    await userEvent.click(await screen.findByTestId('create-btn'))
    await screen.findByTestId('new-repo-form')
    await userEvent.click(screen.getByTestId('form-cancel'))
    expect(await screen.findByTestId('folder-verdict')).toBeInTheDocument()
    await userEvent.click(await screen.findByTestId('create-btn'))
    await screen.findByTestId('name-free')
    await userEvent.click(screen.getByTestId('form-next'))
    expect(m.startAddJob).toHaveBeenCalledWith(expect.objectContaining({ kind: 'create', folder: `${HOME}/dev/new-idea`, name: 'new-idea', owner: 'oren', visibility: 'private' }))
    expect(await screen.findByTestId('job-progress')).toBeInTheDocument()
  })

  it('a folder with a job in flight resumes at progress instead of the form (R34)', async () => {
    m.getAddJobFor.mockResolvedValue(job('failed'))
    await toVerdict()
    await userEvent.click(await screen.findByTestId('create-btn'))
    expect(await screen.findByTestId('job-failed')).toBeInTheDocument()
    expect(screen.queryByTestId('new-repo-form')).not.toBeInTheDocument()
  })

  it('"Clone from GitHub instead" opens the clone step', async () => {
    m.ghSearchRepos.mockResolvedValue({ query: '', repos: [] })
    await toVerdict()
    await userEvent.click(await screen.findByTestId('clone-btn'))
    expect(await screen.findByTestId('clone-step')).toBeInTheDocument()
  })

  it('clone into a new folder starts a clone job on the real contract', async () => {
    m.ghSearchRepos.mockResolvedValue({ query: '', repos: [{ full_name: 'oren/budget-bot', owner: 'oren', name: 'budget-bot', private: true, description: null, pushed_at: null, repo_id: null, already_added: false }] })
    const cloning: AddJob = { ...job('running'), kind: 'clone', folder: `${HOME}/dev/new-idea/budget-bot` }
    m.startAddJob.mockResolvedValue(cloning)
    m.getAddJobFor.mockImplementation(async (f: string) => (f === cloning.folder ? cloning : null))
    await toVerdict()
    await userEvent.click(await screen.findByTestId('clone-btn'))
    await userEvent.click(await screen.findByTestId('repo-option'))
    await userEvent.click(screen.getByTestId('clone-go'))
    expect(m.startAddJob).toHaveBeenCalledWith({ kind: 'clone', folder: `${HOME}/dev/new-idea/budget-bot`, source: 'oren/budget-bot' })
    expect(await screen.findByTestId('job-progress')).toBeInTheDocument()
  })

  it('Back from the review keeps what was typed in the form', async () => {
    m.folderVerdict.mockResolvedValue(verdict({ verdict: 'files_no_git' }))
    m.reviewFolder.mockResolvedValue({ folder: '', visibility: 'private', files: [], secret_count: 0, big_count: 0, warning: 'none', total: 0, truncated: false })
    await toVerdict()
    await userEvent.click(await screen.findByTestId('create-btn'))
    await screen.findByTestId('name-free')
    await userEvent.clear(screen.getByTestId('repo-name'))
    await userEvent.type(screen.getByTestId('repo-name'), 'kept-name')
    expect(await screen.findByText('oren/kept-name is free')).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('form-next'))
    await userEvent.click(await screen.findByTestId('review-back'))
    expect(await screen.findByTestId('repo-name')).toHaveValue('kept-name')
  })

  it('a files folder goes to review, not straight to the job', async () => {
    m.folderVerdict.mockResolvedValue(verdict({ verdict: 'files_no_git' }))
    m.reviewFolder.mockResolvedValue({ folder: '', visibility: 'private', files: [], secret_count: 0, big_count: 0, warning: 'none', total: 0, truncated: false })
    await toVerdict()
    await userEvent.click(await screen.findByTestId('create-btn'))
    await screen.findByTestId('name-free')
    await userEvent.click(screen.getByTestId('form-next'))
    expect(m.startAddJob).not.toHaveBeenCalled()
    expect(await screen.findByTestId('review-step')).toBeInTheDocument()
  })
})
