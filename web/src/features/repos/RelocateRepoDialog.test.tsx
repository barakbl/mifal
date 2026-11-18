import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import { RelocateRepoDialog, useRelocateRepoDialog } from './RelocateRepoDialog'
import { makeList, makeRepo, renderApp, stubMatchMedia } from './testUtils'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { completePath: vi.fn(), inspectPath: vi.fn(), updateRepo: vi.fn(), listRepos: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue(makeList([makeRepo({ state: 'missing' })]))
  m.completePath.mockResolvedValue({ prefix: '', entries: [] })
  m.inspectPath.mockResolvedValue({
    input: '/new', path: '/Users/me/new/widgets', exists: true, is_dir: true, is_git: true, git_root: '/Users/me/new/widgets',
    github: 'acme/widgets', suggested_id: 'widgets-2', suggested_name: 'widgets', has_mifal: true, legacy_install: false,
    // same GitHub remote as the repo being relocated: fine
    conflict: { kind: 'github', repo_id: 'widgets' }, error: null,
  })
  useRelocateRepoDialog.setState({ repoId: 'widgets' })
})

describe('RelocateRepoDialog', () => {
  it('moves the repo to the new path', async () => {
    m.updateRepo.mockResolvedValue(makeRepo({ path: '/Users/me/new/widgets' }))
    renderApp(<RelocateRepoDialog />)
    expect(await screen.findByText('Relocate Widgets')).toBeInTheDocument()
    await userEvent.type(screen.getByTestId('relocate-path'), '/new')
    await screen.findByTestId('inspect-git')
    await userEvent.click(screen.getByTestId('relocate-submit'))
    await waitFor(() => expect(m.updateRepo).toHaveBeenCalledWith('widgets', { path: '/Users/me/new/widgets' }))
    await waitFor(() => expect(useRelocateRepoDialog.getState().repoId).toBeNull())
  })

  it('shows the server error', async () => {
    m.updateRepo.mockRejectedValue(new Error('GitHub remote differs'))
    renderApp(<RelocateRepoDialog />)
    await userEvent.type(await screen.findByTestId('relocate-path'), '/new')
    await screen.findByTestId('inspect-git')
    await userEvent.click(screen.getByTestId('relocate-submit'))
    expect(await screen.findByTestId('relocate-error')).toHaveTextContent('GitHub remote differs')
  })
})
