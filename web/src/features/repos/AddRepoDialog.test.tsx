import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api, HttpError } from '@/lib/api/client'
import type { PathInspection } from '@/lib/api/types'
import { AddRepoDialog, useAddRepoDialog } from './AddRepoDialog'
import { makeRepo, renderApp, stubMatchMedia } from './testUtils'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { completePath: vi.fn(), inspectPath: vi.fn(), addRepo: vi.fn(), listRepos: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

function insp(over: Partial<PathInspection> = {}): PathInspection {
  return {
    input: '~/dev/bblog', path: '/Users/me/dev/bblog', exists: true, is_dir: true, is_git: true, git_root: '/Users/me/dev/bblog',
    github: 'me/bblog', suggested_id: 'bblog', suggested_name: 'bblog', has_mifal: false, legacy_install: false, conflict: null,
    error: null, ...over,
  }
}

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue({ repos: [], last_repo: null, running_total: 0, max_concurrent_total: 5 })
  m.completePath.mockImplementation(async (prefix: string) => ({
    prefix,
    entries: prefix === '~/dev/b'
      ? [
        { name: 'bblog', path: '/Users/me/dev/bblog', display: '~/dev/bblog', is_git: true },
        { name: 'books', path: '/Users/me/dev/books', display: '~/dev/books', is_git: false },
      ]
      : [],
  }))
  m.inspectPath.mockResolvedValue(insp())
  useAddRepoDialog.setState({ isOpen: true })
})

describe('AddRepoDialog', () => {
  it('autocompletes with the keyboard, inspects and adds with explore on', async () => {
    m.addRepo.mockResolvedValue({ repo: makeRepo({ id: 'bblog', name: 'bblog' }), explore_run: null, notes: ['Cleaned up .core'] })
    const { router } = renderApp(<AddRepoDialog />)
    const input = await screen.findByTestId('add-repo-path')
    await userEvent.type(input, '~/dev/b')
    const options = await screen.findAllByTestId('path-suggestion')
    expect(options).toHaveLength(2)
    // the folder name, not the shared parent path (which truncates to the same text on every line)
    expect(options[0]).toHaveTextContent(/^bblog/)
    expect(options[0].querySelector('[title]')).toHaveAttribute('title', '~/dev/bblog')
    expect(options[0]).toHaveAttribute('aria-selected', 'true')
    await userEvent.keyboard('{ArrowDown}')
    expect(screen.getAllByTestId('path-suggestion')[1]).toHaveAttribute('aria-selected', 'true')
    await userEvent.keyboard('{ArrowUp}{Tab}')
    expect(input).toHaveValue('~/dev/bblog/')
    expect(await screen.findByTestId('inspect-git')).toBeInTheDocument()
    expect(screen.getByTestId('inspect-github')).toHaveTextContent('me/bblog')
    expect(screen.getByTestId('add-repo-id')).toHaveValue('bblog')
    expect(screen.getByTestId('add-repo-explore')).toBeChecked()
    await userEvent.click(screen.getByTestId('add-repo-submit'))
    await waitFor(() => expect(m.addRepo).toHaveBeenCalledWith({ path: '/Users/me/dev/bblog', id: 'bblog', name: 'bblog', explore: true }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/r/bblog'))
    expect(useAddRepoDialog.getState().isOpen).toBe(false)
  })

  it('Escape closes the suggestions first, the dialog second', async () => {
    renderApp(<AddRepoDialog />)
    await userEvent.type(await screen.findByTestId('add-repo-path'), '~/dev/b')
    await screen.findAllByTestId('path-suggestion')
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByTestId('path-suggestions')).toBeNull()
    expect(useAddRepoDialog.getState().isOpen).toBe(true)
    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(useAddRepoDialog.getState().isOpen).toBe(false))
  })

  it('offers the git root when the folder is inside a repo', async () => {
    m.inspectPath.mockImplementation(async (p: string) =>
      p === '~/dev/bblog'
        ? insp()
        : insp({ path: '/Users/me/dev/bblog/src', is_git: true, git_root: '/Users/me/dev/bblog', error: 'Not the top level of the repo.' }))
    renderApp(<AddRepoDialog />)
    await userEvent.type(await screen.findByTestId('add-repo-path'), '/Users/me/dev/bblog/src')
    await userEvent.click(await screen.findByTestId('use-git-root'))
    expect(screen.getByTestId('add-repo-path')).toHaveValue('~/dev/bblog')
    expect(await screen.findByTestId('inspect-git')).toBeInTheDocument()
  })

  it('blocks adding on a conflict and links to the existing repo', async () => {
    m.inspectPath.mockResolvedValue(insp({ conflict: { kind: 'path', repo_id: 'blog' }, error: 'Already added as blog.' }))
    renderApp(<AddRepoDialog />)
    await userEvent.type(await screen.findByTestId('add-repo-path'), '/x')
    expect(await screen.findByTestId('inspect-conflict')).toHaveTextContent('blog')
    expect(screen.getByRole('link', { name: 'blog' })).toHaveAttribute('href', '/r/blog')
    expect(screen.getByTestId('add-repo-submit')).toBeDisabled()
    expect(screen.queryByTestId('inspect-error')).toBeNull() // said once, not as an error line too
  })

  it('closes the suggestions once the path is exactly a suggested folder', async () => {
    renderApp(<AddRepoDialog />)
    const input = await screen.findByTestId('add-repo-path')
    await userEvent.type(input, '~/dev/b')
    await screen.findAllByTestId('path-suggestion')
    m.completePath.mockImplementation(async (prefix: string) => ({
      prefix, entries: [{ name: 'bblog', path: '/Users/me/dev/bblog', display: '~/dev/bblog', is_git: true }],
    }))
    await userEvent.type(input, 'blog')
    await waitFor(() => expect(screen.queryByTestId('path-suggestions')).toBeNull())
  })

  it('shows notes for existing and legacy data, a missing GitHub remote, and server errors inline', async () => {
    m.inspectPath.mockResolvedValue(insp({ github: null, has_mifal: true, legacy_install: true }))
    m.addRepo.mockRejectedValue(new HttpError(409, 'Path already registered as blog'))
    renderApp(<AddRepoDialog />)
    await userEvent.type(await screen.findByTestId('add-repo-path'), '/x')
    expect(await screen.findByTestId('inspect-no-github')).toHaveTextContent('connect it later')
    expect(screen.getByTestId('inspect-has-mifal')).toHaveTextContent('Existing mifal data will be kept')
    expect(screen.getByTestId('inspect-legacy')).toHaveTextContent('old per-repo install will be cleaned up')
    await userEvent.click(screen.getByTestId('add-repo-explore'))
    await userEvent.click(screen.getByTestId('add-repo-submit'))
    expect(await screen.findByTestId('add-repo-error')).toHaveTextContent('already registered')
    expect(m.addRepo).toHaveBeenCalledWith(expect.objectContaining({ explore: false }))
  })

  it('validates the id', async () => {
    renderApp(<AddRepoDialog />)
    await userEvent.type(await screen.findByTestId('add-repo-path'), '/x')
    const id = await screen.findByTestId('add-repo-id')
    await waitFor(() => expect(id).toHaveValue('bblog'))
    await userEvent.clear(id)
    await userEvent.type(id, '-bad')
    expect(screen.getByTestId('add-repo-submit')).toBeDisabled()
    expect(screen.getByRole('alert')).toHaveTextContent(/lowercase/i)
  })
})
