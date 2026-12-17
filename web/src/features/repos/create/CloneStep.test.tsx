import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { GitHubRepoItem } from '@/lib/api/types'
import { renderApp } from '../testUtils'
import { CloneStep } from './CloneStep'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { ghSearchRepos: vi.fn() } }
})
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const NOW = Date.parse('2026-12-18T12:00:00Z')
const repo = (full_name: string, over: Partial<GitHubRepoItem> = {}): GitHubRepoItem => ({
  full_name, owner: full_name.split('/')[0]!, name: full_name.split('/')[1]!, private: true, description: null,
  pushed_at: '2026-12-17T08:41:00Z', repo_id: null, already_added: false, ...over,
})
const REPOS = [
  repo('orenk/budget-bot', { repo_id: 'budget-bot', already_added: true, description: 'Telegram bot' }),
  repo('harbor-tools/harbor-api', { description: 'Booking API for marina berths.' }),
  repo('orenk/dotfiles', { private: false }),
]

function setup(over: Partial<React.ComponentProps<typeof CloneStep>> = {}) {
  const onClone = vi.fn()
  renderApp(<CloneStep display="~/dev/new-idea" empty onBack={vi.fn()} onClone={onClone} onNavigate={vi.fn()} now={NOW} {...over} />)
  return { onClone }
}

beforeEach(() => {
  vi.resetAllMocks()
  m.ghSearchRepos.mockResolvedValue({ query: '', repos: REPOS })
})

describe('CloneStep', () => {
  it('shows a skeleton while loading, then the list (R27, R28)', async () => {
    m.ghSearchRepos.mockReturnValue(new Promise(() => {}))
    setup()
    expect(screen.getByTestId('clone-loading')).toBeInTheDocument()
    expect(screen.getByTestId('clone-go')).toBeDisabled()
  })

  it('lists repos, filters by search and clones the picked one into a new folder', async () => {
    const { onClone } = setup()
    const opts = await screen.findAllByTestId('repo-option')
    expect(opts).toHaveLength(3)
    expect(opts[1]).toHaveTextContent('Pushed 1 d ago')
    await userEvent.type(screen.getByTestId('clone-q'), 'harbor')
    expect(screen.getAllByTestId('repo-option')).toHaveLength(1)
    await userEvent.click(screen.getByTestId('repo-option'))
    expect(screen.getByTestId('into-new')).toBeChecked()
    expect(screen.getByText('~/dev/new-idea/harbor-api')).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('clone-go'))
    expect(onClone).toHaveBeenCalledWith('harbor-tools/harbor-api', true)
  })

  it('no results (R29)', async () => {
    setup()
    await screen.findAllByTestId('repo-option')
    await userEvent.type(screen.getByTestId('clone-q'), 'zzzz')
    expect(screen.getByTestId('clone-empty')).toHaveTextContent('No repo matches “zzzz”')
  })

  it('a pasted URL is recognised, also for a repo that is not yours (R30)', async () => {
    const { onClone } = setup()
    await screen.findAllByTestId('repo-option')
    await userEvent.type(screen.getByTestId('clone-q'), 'https://github.com/someone/else.git')
    expect(screen.getByTestId('clone-recognised')).toHaveTextContent('Recognised someone/else from the pasted URL.')
    expect(screen.getByTestId('repo-option')).toHaveTextContent('Public')
    await userEvent.click(screen.getByTestId('clone-go'))
    expect(onClone).toHaveBeenCalledWith('someone/else', true)
  })

  it('an already added repo links to it and cannot be cloned (R31)', async () => {
    setup()
    const opt = (await screen.findAllByTestId('repo-option'))[0]
    await userEvent.click(opt)
    const added = screen.getByTestId('clone-added')
    expect(added).toHaveTextContent('orenk/budget-bot is already added as ‘budget-bot’')
    expect(within(added).getByRole('link', { name: 'Open it' })).toHaveAttribute('href', '/r/budget-bot')
    expect(screen.getByTestId('clone-go')).toBeDisabled()
  })

  it('"itself" is only for an empty folder', async () => {
    setup({ empty: false })
    await userEvent.click((await screen.findAllByTestId('repo-option'))[2])
    expect(screen.getByTestId('into-here')).toBeDisabled()
  })

  it('says so when the list cannot be loaded', async () => {
    m.ghSearchRepos.mockRejectedValue(new Error('x'))
    setup()
    expect(await screen.findByTestId('clone-failed')).toBeInTheDocument()
  })
})
