import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api, HttpError } from '@/lib/api/client'
import type { FolderEntry, FolderListing, FolderVerdict } from '@/lib/api/types'
import { makeRepo, renderApp, stubMatchMedia } from '../testUtils'
import { AddRepoDialog, useAddRepoDialog } from '../AddRepoDialog'
import { FolderBrowser } from './FolderBrowser'
import { CliCommand } from './FolderVerdict'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      completePath: vi.fn(), inspectPath: vi.fn(), addRepo: vi.fn(), listRepos: vi.fn(),
      browseFolder: vi.fn(), folderVerdict: vi.fn(), makeFolder: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const HOME = '/Users/oren'
const entry = (name: string, over: Partial<FolderEntry> = {}): FolderEntry => ({
  name, path: `${HOME}/dev/${name}`, display: `~/dev/${name}`, is_git: false, github: null, repo_id: null, ...over,
})
function listing(over: Partial<FolderListing> = {}): FolderListing {
  return {
    path: `${HOME}/dev`, display: '~/dev', parent: { path: HOME, display: '~' },
    breadcrumbs: [{ name: '~', path: HOME }, { name: 'dev', path: `${HOME}/dev` }],
    shortcuts: [{ label: 'Home', path: HOME, kind: 'home' }], entries: [], hidden_count: 0, ...over,
  }
}
function verdict(over: Partial<FolderVerdict> = {}): FolderVerdict {
  return {
    path: `${HOME}/dev`, display: '~/dev', verdict: 'empty', is_git: false, github: null, repo_id: null, repo_name: null, top: null, ...over,
  }
}
const err = (status: number, reason: string, detail = 'Permission denied: /Users/oren/dev/locked-vault') =>
  new HttpError(status, detail, { detail, reason })

function renderBrowser(props: Partial<React.ComponentProps<typeof FolderBrowser>> = {}) {
  return renderApp(<FolderBrowser onBack={vi.fn()} onChoose={vi.fn()} onNavigate={vi.fn()} {...props} />)
}

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue({ repos: [], last_repo: null, running_total: 0, max_concurrent_total: 5 })
  m.completePath.mockResolvedValue({ prefix: '', entries: [] })
  m.browseFolder.mockResolvedValue(listing())
  m.folderVerdict.mockResolvedValue(verdict())
})

describe('FolderBrowser states', () => {
  it('lists repos before folders, with the GitHub name and an Added link', async () => {
    m.browseFolder.mockResolvedValue(listing({
      entries: [entry('notes'), entry('bblog', { is_git: true, github: 'oren/bblog', repo_id: 'bblog' })],
    }))
    const { router } = renderBrowser()
    const rows = await screen.findAllByTestId('folder-entry')
    expect(rows.map((r) => r.dataset.entry)).toEqual(['bblog', 'notes'])
    expect(rows[0]).toHaveTextContent('oren/bblog')
    await userEvent.click(screen.getByTestId('entry-added'))
    expect(router.state.location.pathname).toBe('/r/bblog')
  })

  it('shows a skeleton while loading, then "Taking longer" with Retry on a fake timer', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      m.browseFolder.mockReturnValue(new Promise(() => {}))
      renderBrowser()
      expect((await screen.findAllByRole('status'))[0]).toHaveTextContent('Loading folder…')
      expect(screen.queryByTestId('browser-slow')).toBeNull()
      await act(async () => { await vi.advanceTimersByTimeAsync(4100) })
      expect(screen.getByTestId('browser-slow')).toHaveTextContent('Taking longer than usual')
      expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument()
    } finally {
      vi.useRealTimers()
    }
  })

  it('shows an empty folder', async () => {
    renderBrowser()
    expect(await screen.findByTestId('browser-empty')).toHaveTextContent('No folders in dev.')
  })

  it('passes show_hidden to the server and shows the hidden count while it is off', async () => {
    m.browseFolder.mockImplementation(async (_p: string, hidden: boolean) => listing({ hidden_count: hidden ? 0 : 3 }))
    renderBrowser()
    expect(await screen.findByTestId('hidden-count')).toHaveTextContent('3 hidden')
    await userEvent.click(screen.getByTestId('show-hidden'))
    await waitFor(() => expect(m.browseFolder).toHaveBeenLastCalledWith('', true))
    await waitFor(() => expect(screen.queryByTestId('hidden-count')).toBeNull())
  })

  it('collapses the middle of a long path and expands it on tap', async () => {
    const names = ['~', 'a', 'b', 'c', 'd', 'e']
    m.browseFolder.mockResolvedValue(listing({ breadcrumbs: names.map((n) => ({ name: n, path: `${HOME}/${n}` })) }))
    renderBrowser()
    await userEvent.click(await screen.findByTestId('crumbs-more'))
    expect(within(screen.getByTestId('breadcrumbs')).getByRole('button', { name: 'b' })).toBeInTheDocument()
  })

  it('refused: plain wording, no status code, no home path, a reason next to the disabled Choose', async () => {
    m.browseFolder.mockRejectedValue(err(403, 'outside_home', `That folder is outside ${HOME}`))
    renderBrowser()
    const box = await screen.findByTestId('browser-outside_home')
    expect(box).toHaveTextContent('Outside your home folder. Browsing is limited to ~.')
    const page = document.body.textContent ?? ''
    expect(page).not.toMatch(/403|\/Users\//)
    expect(screen.getByTestId('choose-disabled')).toBeDisabled()
    expect(screen.getByTestId('choose-reason')).toHaveTextContent('Pick a folder under ~')
    m.browseFolder.mockResolvedValue(listing())
    await userEvent.click(screen.getByTestId('browser-back-home'))
    await waitFor(() => expect(m.browseFolder).toHaveBeenLastCalledWith('', false))
  })

  it('unreadable: no raw OS error, no home path', async () => {
    m.browseFolder.mockRejectedValue(err(403, 'unreadable'))
    renderBrowser()
    const box = await screen.findByTestId('browser-unreadable')
    expect(box).toHaveTextContent('mifal can’t read this folder')
    expect(document.body.textContent ?? '').not.toMatch(/Permission denied|403|\/Users\//)
    expect(screen.getByTestId('choose-reason')).toBeInTheDocument()
  })

  it('New folder: exists and bad name are plain alerts; a good name opens the new folder', async () => {
    renderBrowser()
    await userEvent.click(await screen.findByTestId('new-folder-btn'))
    const input = screen.getByTestId('new-folder-input')
    m.makeFolder.mockRejectedValueOnce(err(409, 'exists', 'idea already exists here'))
    await userEvent.type(input, 'idea{Enter}')
    expect(await screen.findByTestId('new-folder-error')).toHaveTextContent('A folder named "idea" already exists in dev. Nothing was changed.')
    await userEvent.clear(input)
    await userEvent.type(input, '../x{Enter}')
    expect(screen.getByTestId('new-folder-error')).toHaveTextContent('Use a plain name: no "/", no "..", not starting with a dot.')
    expect(m.makeFolder).toHaveBeenCalledTimes(1)
    await userEvent.clear(input)
    m.makeFolder.mockResolvedValue({ path: `${HOME}/dev/fresh`, display: '~/dev/fresh' })
    await userEvent.type(input, 'fresh{Enter}')
    await waitFor(() => expect(m.browseFolder).toHaveBeenLastCalledWith(`${HOME}/dev/fresh`, false))
  })
})

describe('Folder verdict', () => {
  it.each([
    ['empty', 'Create a new project'],
    ['files_no_git', 'Create after review'],
    ['git_no_remote', 'Create on GitHub and push history'],
  ] as const)('%s shows its offer as text, with no button until #1022', async (kind, title) => {
    m.folderVerdict.mockResolvedValue(verdict({ verdict: kind }))
    renderBrowser()
    expect(await screen.findByTestId(`offer-${kind}`)).toHaveTextContent(title)
    expect(screen.queryByTestId('create-btn')).toBeNull()
    expect(screen.getByTestId('cli-command-text')).toHaveTextContent(/^mifal repo add --create ~\//)
  })

  it('offers the create button when the create flow is plugged in', async () => {
    const onCreate = vi.fn()
    m.folderVerdict.mockResolvedValue(verdict({ verdict: 'empty' }))
    renderBrowser({ onCreate })
    await userEvent.click(await screen.findByTestId('create-btn'))
    expect(onCreate).toHaveBeenCalledWith('empty', `${HOME}/dev`)
  })

  it('ready: Add hands the folder to the form', async () => {
    const onChoose = vi.fn()
    m.folderVerdict.mockResolvedValue(verdict({ verdict: 'ready', is_git: true, github: 'oren/dev' }))
    renderBrowser({ onChoose })
    expect(await screen.findByTestId('offer-add')).toHaveTextContent('Ready to add')
    await userEvent.click(screen.getByTestId('choose-folder'))
    expect(onChoose).toHaveBeenCalledWith('~/dev')
  })

  it('inside_repo: the button opens the top folder', async () => {
    m.folderVerdict.mockResolvedValue(verdict({ verdict: 'inside_repo', top: { path: `${HOME}/dev/app`, display: '~/dev/app' } }))
    renderBrowser()
    await userEvent.click(await screen.findByTestId('go-top'))
    await waitFor(() => expect(m.browseFolder).toHaveBeenLastCalledWith(`${HOME}/dev/app`, false))
  })

  it('added: links to the repo', async () => {
    m.folderVerdict.mockResolvedValue(verdict({ verdict: 'added', repo_id: 'bblog', repo_name: 'bblog', github: 'oren/bblog', is_git: true }))
    const { router } = renderBrowser()
    expect(await screen.findByTestId('offer-added')).toHaveTextContent('Already added as ‘bblog’')
    await userEvent.click(screen.getByTestId('open-repo'))
    expect(router.state.location.pathname).toBe('/r/bblog')
  })

  it('the CLI command wraps at spaces and copies', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
    renderApp(<CliCommand command="mifal repo add ~/dev/new-idea" />)
    const code = screen.getByTestId('cli-command-text')
    expect(code.className).not.toMatch(/break-all|break-words/)
    expect(code.className).toContain('whitespace-normal')
    await userEvent.click(screen.getByRole('button', { name: 'Copy command' }))
    expect(writeText).toHaveBeenCalledWith('mifal repo add ~/dev/new-idea')
  })
})

describe('Add repo dialog', () => {
  it('Browse… opens the browser; Add fills the path field and keeps autocomplete', async () => {
    stubMatchMedia(true) // the phone layout: the form with Browse…
    m.inspectPath.mockResolvedValue({ input: '', path: `${HOME}/dev`, exists: true, is_dir: true, is_git: true, git_root: `${HOME}/dev`, github: null, suggested_id: 'dev', suggested_name: 'dev', has_mifal: false, conflict: null, error: null })
    m.folderVerdict.mockResolvedValue(verdict({ verdict: 'ready', is_git: true, github: 'oren/dev' }))
    useAddRepoDialog.setState({ isOpen: true })
    renderApp(<AddRepoDialog />)
    await userEvent.click(await screen.findByTestId('add-repo-browse'))
    await userEvent.click(await screen.findByTestId('choose-folder'))
    expect(await screen.findByTestId('add-repo-path')).toHaveValue('~/dev')
    expect(m.makeFolder).not.toHaveBeenCalled()
    void makeRepo
  })
})

describe('touch targets (source)', () => {
  const root = join(__dirname, '..', '..', '..')
  it('has one cancel size rule and 44px classes on the New folder controls', () => {
    const src = readFileSync(join(__dirname, 'NewFolderRow.tsx'), 'utf8')
    expect((src.match(/new-folder-cancel/g) ?? []).length).toBe(1)
    expect(src).toMatch(/pointer-coarse:size-11/)
    expect(src).toMatch(/pointer-coarse:h-11/)
    const css: string[] = []
    const walk = (d: string) => {
      for (const f of readdirSync(d)) {
        const p = join(d, f)
        if (statSync(p).isDirectory()) walk(p)
        else if (p.endsWith('.css')) css.push(readFileSync(p, 'utf8'))
      }
    }
    walk(root)
    expect(css.join('\n')).not.toContain('.nf-cancel')
    expect(readFileSync(join(__dirname, 'FolderVerdict.tsx'), 'utf8')).not.toContain('break-all"')
  })
})
