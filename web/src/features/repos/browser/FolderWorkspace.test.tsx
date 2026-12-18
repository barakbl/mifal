import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { Dialog } from '@/components/ui/dialog'
import { api, HttpError } from '@/lib/api/client'
import type { FolderEntry, FolderListing, FolderVerdict } from '@/lib/api/types'
import { AddRepoDialog, useAddRepoDialog } from '../AddRepoDialog'
import { makeRepo, renderApp, stubMatchMedia } from '../testUtils'
import { FolderWorkspace } from './FolderWorkspace'
import { planColumns } from './useColumns'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      completePath: vi.fn(), inspectPath: vi.fn(), addRepo: vi.fn(), listRepos: vi.fn(),
      browseFolder: vi.fn(), folderVerdict: vi.fn(), makeFolder: vi.fn(),
      getAddJobFor: vi.fn(), ghOwners: vi.fn(), addOptions: vi.fn(), ghNameFree: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const HOME = '/Users/oren'
const DEV = `${HOME}/dev`
const entry = (dir: string, name: string, over: Partial<FolderEntry> = {}): FolderEntry => ({
  name, path: `${dir}/${name}`, display: `~${dir.slice(HOME.length)}/${name}`, is_git: false, github: null, repo_id: null, ...over,
})
const crumbs = (...names: string[]) => names.map((name, i) => ({ name: i === 0 ? '~' : name, path: [HOME, ...names.slice(1, i + 1)].join('/') }))
function listing(path: string, entries: FolderEntry[], hidden = 0): FolderListing {
  const names = path === HOME ? ['~'] : ['~', ...path.slice(HOME.length + 1).split('/')]
  return {
    path, display: path === HOME ? '~' : `~${path.slice(HOME.length)}`, parent: path === HOME ? null : { path: HOME, display: '~' },
    breadcrumbs: crumbs(...names), shortcuts: [{ label: 'Home', path: HOME, kind: 'home' }], entries, hidden_count: hidden,
  }
}
const TREE: Record<string, FolderListing> = {
  [HOME]: listing(HOME, [entry(HOME, 'notes', { is_git: true, github: 'orenk/notes' }), entry(HOME, 'Desktop'), entry(HOME, 'dev')], 3),
  [DEV]: listing(DEV, [
    entry(DEV, 'budget-bot', { is_git: true, github: 'orenk/budget-bot', repo_id: 'budget-bot' }),
    entry(DEV, 'harbor-api', { is_git: true, github: 'harbor-tools/harbor-api' }),
    entry(DEV, 'trailmap', { is_git: true }),
    entry(DEV, 'clients'), entry(DEV, 'experiments'), entry(DEV, 'locked-vault'),
  ], 1),
  [`${DEV}/harbor-api`]: listing(`${DEV}/harbor-api`, [entry(`${DEV}/harbor-api`, 'cmd'), entry(`${DEV}/harbor-api`, 'internal')]),
  [`${DEV}/experiments`]: listing(`${DEV}/experiments`, []),
  [`${DEV}/trailmap`]: listing(`${DEV}/trailmap`, []),
  [`${HOME}/Desktop`]: listing(`${HOME}/Desktop`, []),
}
const err = (status: number, reason: string) => new HttpError(status, 'x', { detail: 'x', reason })
const verdictOf = (path: string, over: Partial<FolderVerdict> = {}): FolderVerdict => ({
  path, display: `~${path.slice(HOME.length)}`, verdict: 'files_no_git', is_git: false, github: null, repo_id: null, repo_name: null, top: null, ...over,
})

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia() // desktop
  m.listRepos.mockResolvedValue({ repos: [], last_repo: null, running_total: 0, max_concurrent_total: 5 })
  m.completePath.mockResolvedValue({ prefix: '', entries: [] })
  m.browseFolder.mockImplementation(async (p: string) => {
    const key = p === '' || p === '~' ? HOME : p.startsWith('~/') ? HOME + p.slice(1) : p
    if (key === `${DEV}/locked-vault`) throw err(403, 'unreadable')
    if (!key.startsWith(HOME)) throw err(403, 'outside_home')
    const l = TREE[key]
    if (!l) throw err(404, 'not_found')
    return l
  })
  m.folderVerdict.mockImplementation(async (p: string) => {
    if (p === `${DEV}/harbor-api`) return verdictOf(p, { verdict: 'ready', is_git: true, github: 'harbor-tools/harbor-api' })
    if (p === `${DEV}/experiments`) return verdictOf(p, { verdict: 'empty' })
    return verdictOf(p)
  })
  m.inspectPath.mockImplementation(async (p: string) => ({
    input: p, path: p, exists: true, is_dir: true, is_git: true, git_root: p, github: 'harbor-tools/harbor-api',
    suggested_id: 'harbor-api', suggested_name: 'harbor-api', has_mifal: false, conflict: null, error: null,
  }))
  useAddRepoDialog.setState({ isOpen: true })
})

const columns = () => screen.getAllByTestId('folder-column')
const entryIn = (col: number, name: string) =>
  within(columns()[col]).getByRole('button', { name: new RegExp(`^${name}`) })
async function open(...names: string[]) {
  renderApp(<AddRepoDialog />)
  await screen.findByTestId('add-repo-workspace')
  for (const [i, n] of names.entries()) {
    await waitFor(() => expect(within(screen.getAllByTestId('folder-column')[i]).getByText(n === 'dev' ? 'dev' : n)).toBeInTheDocument())
    await userEvent.click(await waitFor(() => entryIn(i, n)))
  }
}

describe('Add repo as a column workspace (desktop)', () => {
  it('shows one column per level, the selected entry highlighted and the verdict on the right', async () => {
    await open('dev', 'harbor-api')
    await screen.findByTestId('offer-add')
    await waitFor(() => expect(columns()).toHaveLength(3))
    expect(columns().map((c) => within(c).getByTestId('column-title').textContent)).toEqual(['Home', 'dev', 'harbor-api'])
    expect(within(columns()[0]).getByTestId('column-count')).toHaveTextContent('3 items')
    expect(entryIn(0, 'dev')).toHaveAttribute('aria-current', 'true')
    expect(entryIn(1, 'harbor-api')).toHaveAttribute('aria-current', 'true')
    expect(entryIn(1, 'harbor-api').className).toMatch(/bg-brand/) // the deepest selection is filled
    expect(entryIn(0, 'dev').className).not.toMatch(/bg-brand/)
    // repos group: GitHub name, "no GitHub remote" and the Added badge
    expect(within(columns()[1]).getByText('harbor-tools/harbor-api')).toBeInTheDocument()
    expect(within(columns()[1]).getByText('git · no GitHub remote')).toBeInTheDocument()
    expect(within(columns()[1]).getByTestId('entry-added')).toHaveTextContent('Added')
    expect(screen.getByTestId('panel-name')).toHaveTextContent('harbor-api')
    expect(screen.getByTestId('breadcrumbs')).toHaveTextContent('harbor-api')
  })

  it('counts the hidden folders per column', async () => {
    await open('dev')
    await waitFor(() => expect(columns()).toHaveLength(2))
    expect(within(columns()[0]).getByTestId('hidden-count')).toHaveTextContent('3 hidden')
    expect(within(columns()[1]).getByTestId('hidden-count')).toHaveTextContent('1 hidden')
    await userEvent.click(screen.getByTestId('show-hidden'))
    await waitFor(() => expect(m.browseFolder).toHaveBeenCalledWith(DEV, true))
    await waitFor(() => expect(screen.queryByTestId('hidden-count')).toBeNull())
  })

  it('picking an entry in a left column drops the deeper columns', async () => {
    await open('dev', 'harbor-api')
    await waitFor(() => expect(columns()).toHaveLength(3))
    await userEvent.click(entryIn(0, 'Desktop'))
    await waitFor(() => expect(columns()).toHaveLength(2))
    expect(columns().map((c) => within(c).getByTestId('column-title').textContent)).toEqual(['Home', 'Desktop'])
    expect(entryIn(0, 'Desktop')).toHaveAttribute('aria-current', 'true')
  })

  it('an empty folder says so in its column', async () => {
    await open('dev', 'experiments')
    expect(await screen.findByTestId('browser-empty')).toHaveTextContent('Empty folder')
    expect(screen.getByTestId('browser-empty')).toHaveTextContent('A good place for a new project.')
    expect(await screen.findByTestId('offer-empty')).toBeInTheDocument()
  })

  it('a repo with no folders in it is not called a place for a new project', async () => {
    m.folderVerdict.mockImplementation(async (p: string) => verdictOf(p, { verdict: 'git_no_remote', is_git: true }))
    await open('dev', 'trailmap')
    const empty = await screen.findByTestId('browser-empty')
    expect(empty).toHaveTextContent('No folders here')
    expect(empty).not.toHaveTextContent('good place for a new project')
  })

  it('an unreadable folder shows plain wording in its own column, with a way back', async () => {
    await open('dev', 'locked-vault')
    const alert = await screen.findByTestId('browser-unreadable')
    expect(alert).toHaveTextContent('mifal can’t read this folder')
    expect(document.body.textContent).not.toMatch(/403|\/Users\//)
    expect(columns().map((c) => within(c).getByTestId('column-title').textContent)).toEqual(['Home', 'dev', 'locked-vault'])
    expect(entryIn(1, 'locked-vault')).toHaveAttribute('aria-current', 'true')
    expect(screen.getByTestId('panel-problem')).toHaveTextContent('Check its permissions')
    await userEvent.click(screen.getByTestId('browser-back-home'))
    expect(await screen.findByTestId('offer-files_no_git')).toBeInTheDocument()
    await waitFor(() => expect(columns()).toHaveLength(2))
  })

  it('typing a path outside ~ is refused in a column and in the panel', async () => {
    renderApp(<AddRepoDialog />)
    const bar = await screen.findByTestId('add-repo-path')
    await waitFor(() => expect(bar).toHaveValue('~')) // home has loaded
    await userEvent.clear(bar)
    await userEvent.type(bar, '/etc/nginx{Enter}')
    expect(await screen.findByTestId('browser-outside_home')).toHaveTextContent('Outside your home folder')
    expect(screen.getByTestId('panel-name')).toHaveTextContent('Pick a folder under ~')
    expect(columns()).toHaveLength(2)
    expect(bar).toHaveValue('/etc/nginx')
  })

  it('walks the columns with the keyboard', async () => {
    renderApp(<AddRepoDialog />)
    await screen.findByTestId('add-repo-workspace')
    await waitFor(() => expect(columns()).toHaveLength(1))
    await waitFor(() => entryIn(0, 'dev'))
    entryIn(0, 'dev').focus()
    await userEvent.keyboard('{ArrowRight}')
    await waitFor(() => expect(columns()).toHaveLength(2))
    await waitFor(() => expect(document.activeElement).toBe(entryIn(1, 'budget-bot')))
    await userEvent.keyboard('{ArrowDown}')
    expect(document.activeElement).toBe(entryIn(1, 'harbor-api'))
    await userEvent.keyboard('{ArrowUp}{ArrowDown}{Enter}')
    await waitFor(() => expect(columns()).toHaveLength(3))
    await waitFor(() => expect(document.activeElement).toBe(entryIn(2, 'cmd')))
    await userEvent.keyboard('{ArrowDown}')
    expect(document.activeElement).toBe(entryIn(2, 'internal'))
    await userEvent.keyboard('{ArrowLeft}')
    expect(document.activeElement).toBe(entryIn(1, 'harbor-api'))
    expect(columns()).toHaveLength(3)
    await userEvent.keyboard('{ArrowLeft}')
    expect(document.activeElement).toBe(entryIn(0, 'dev'))
    await waitFor(() => expect(columns()).toHaveLength(2))
  })

  it('adds a ready repo from the panel with its name and Explore now', async () => {
    m.addRepo.mockResolvedValue({ repo: makeRepo({ id: 'harbor-api', name: 'harbor-api' }), explore_run: null, notes: [] })
    const { router } = renderApp(<AddRepoDialog />)
    await screen.findByTestId('add-repo-workspace')
    await waitFor(() => entryIn(0, 'dev'))
    await userEvent.click(entryIn(0, 'dev'))
    await waitFor(() => entryIn(1, 'harbor-api'))
    await userEvent.click(entryIn(1, 'harbor-api'))
    const name = await screen.findByTestId('add-repo-name')
    await waitFor(() => expect(name).toHaveValue('harbor-api'))
    expect(screen.getByTestId('add-repo-explore')).toBeChecked()
    expect(screen.getByTestId('cli-command-text')).toHaveTextContent('mifal repo add ~/dev/harbor-api')
    await waitFor(() => expect(screen.getByTestId('choose-folder')).toBeEnabled())
    await userEvent.click(screen.getByTestId('choose-folder'))
    await waitFor(() => expect(m.addRepo).toHaveBeenCalledWith({ path: `${DEV}/harbor-api`, id: 'harbor-api', name: 'harbor-api', explore: true }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/r/harbor-api'))
    expect(useAddRepoDialog.getState().isOpen).toBe(false)
  })

  it('offers Clone from GitHub and New folder for a plain folder, and opens the New folder row in its column', async () => {
    await open('dev')
    expect(await screen.findByTestId('offer-clone')).toHaveTextContent('Clone into dev…')
    expect(screen.getByTestId('panel-summary')).toHaveTextContent('6 folders here, 3 of them repos.')
    await userEvent.click(screen.getByTestId('panel-new-folder'))
    expect(await within(columns()[1]).findByTestId('new-folder-row')).toBeInTheDocument()
  })

  it('Create a new project opens the form in the right panel: the columns stay, a column click leaves it', async () => {
    m.getAddJobFor.mockResolvedValue(null)
    m.ghOwners.mockResolvedValue({ user: 'oren', owners: ['oren'] })
    m.addOptions.mockResolvedValue({ owner: null, visibility: null })
    m.ghNameFree.mockResolvedValue({ owner: 'oren', name: 'experiments', free: true })
    await open('dev', 'experiments')
    await userEvent.click(await screen.findByTestId('create-btn'))
    expect(await screen.findByTestId('new-repo-form')).toBeInTheDocument()
    expect(screen.getByTestId('panel-title')).toHaveTextContent('New GitHub repo')
    expect(screen.getByTestId('panel-eyebrow')).toHaveTextContent('~/dev/experiments')
    expect(screen.queryByTestId('folder-panel')).toBeNull()
    expect(columns()).toHaveLength(3)
    expect(entryIn(1, 'experiments')).toHaveAttribute('aria-current', 'true')
    // the chevron goes back to the verdict
    await userEvent.click(screen.getByTestId('panel-back'))
    expect(await screen.findByTestId('folder-panel')).toBeInTheDocument()
    expect(screen.queryByTestId('new-repo-form')).toBeNull()
    // and so does moving in a column
    await userEvent.click(await screen.findByTestId('create-btn'))
    await screen.findByTestId('new-repo-form')
    await userEvent.click(entryIn(1, 'trailmap'))
    expect(await screen.findByTestId('folder-panel')).toBeInTheDocument()
    expect(screen.queryByTestId('new-repo-form')).toBeNull()
  })

  it('a locked workspace (Progress, Kickoff) keeps the folder: a column click moves nothing', async () => {
    const onLeave = vi.fn()
    renderApp(
      <Dialog open>
        <FolderWorkspace initialPath={`${DEV}/experiments`} onClose={vi.fn()} onNavigate={vi.fn()} panel={<aside data-testid="step-panel" />} onLeavePanel={onLeave} lockColumns />
      </Dialog>,
    )
    await screen.findByTestId('step-panel')
    await waitFor(() => expect(columns()).toHaveLength(3))
    const cols = screen.getByTestId('folder-columns')
    expect(cols).toHaveAttribute('data-locked', 'true')
    expect(cols).toHaveAttribute('inert')
    // inert blocks real clicks; a programmatic one must not move the folder either
    entryIn(1, 'trailmap').click()
    expect(onLeave).not.toHaveBeenCalled()
    expect(entryIn(1, 'experiments')).toHaveAttribute('aria-current', 'true')
  })

  it('the close button closes the dialog', async () => {
    renderApp(<AddRepoDialog />)
    await userEvent.click(await screen.findByTestId('add-repo-close'))
    expect(useAddRepoDialog.getState().isOpen).toBe(false)
  })
})

describe('planColumns', () => {
  const dev = TREE[DEV]
  it('keeps the folders above while the next one loads', () => {
    const p = planColumns({ path: `${DEV}/sandbox`, listing: undefined, stale: dev, error: null, lastGood: dev })
    expect(p.ancestors.map((a) => a.crumb.name)).toEqual(['~', 'dev'])
    expect(p.ancestors[1].selected).toBe(`${DEV}/sandbox`)
    expect(p.tail).toMatchObject({ kind: 'loading', name: 'sandbox' })
  })
  it('shows a lone loading column before anything has loaded', () => {
    const p = planColumns({ path: '', listing: undefined, stale: undefined, error: null, lastGood: null })
    expect(p.ancestors).toEqual([])
    expect(p.tail).toMatchObject({ kind: 'loading', name: 'Home' })
  })
})
