import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import { renderApp } from '../testUtils'
import { NewRepoForm } from './NewRepoForm'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { ghOwners: vi.fn(), ghNameFree: vi.fn(), addOptions: vi.fn() } }
})
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const OWNERS = { user: 'orenk', owners: ['orenk', 'harbor-tools'] }

function setup(over: Partial<React.ComponentProps<typeof NewRepoForm>> = {}, options: Record<string, unknown> = { owner: 'orenk', visibility: 'private' }) {
  m.ghOwners.mockResolvedValue(OWNERS)
  m.addOptions.mockResolvedValue({ design_available: false, parent: '', ...options })
  const onNext = vi.fn()
  const onBack = vi.fn()
  renderApp(<NewRepoForm kind="create" display="~/dev/new-idea" onBack={onBack} onNext={onNext} debounceMs={0} {...over} />)
  return { onNext, onBack }
}

beforeEach(() => {
  vi.resetAllMocks()
  m.ghNameFree.mockResolvedValue({ owner: 'orenk', name: 'new-idea', free: true })
})

describe('NewRepoForm', () => {
  it('starts with the folder name, the last used owner and visibility, and says the name is free (R17, R45)', async () => {
    setup({}, { owner: 'harbor-tools', visibility: 'public' })
    expect(await screen.findByTestId('name-free')).toHaveTextContent('harbor-tools/new-idea is free')
    expect(screen.getByTestId('repo-name')).toHaveValue('new-idea')
    expect(screen.getByTestId('owner-btn')).toHaveAccessibleName('Owner: harbor-tools')
    expect(screen.getByTestId('vis-public')).toHaveAttribute('aria-pressed', 'true')
    expect(m.ghNameFree).toHaveBeenCalledWith('harbor-tools', 'new-idea')
  })

  it('falls back to your own account and private without saved settings', async () => {
    setup({}, {})
    expect(await screen.findByTestId('name-free')).toBeInTheDocument()
    expect(screen.getByTestId('owner-btn')).toHaveAccessibleName('Owner: orenk')
    expect(screen.getByTestId('vis-private')).toHaveAttribute('aria-pressed', 'true')
  })

  it('a taken name shows the error, offers a suffix and blocks Continue (R18)', async () => {
    m.ghNameFree.mockResolvedValue({ owner: 'orenk', name: 'new-idea', free: false })
    const { onNext } = setup()
    const taken = await screen.findByTestId('name-taken')
    expect(taken).toHaveTextContent('orenk/new-idea already exists on GitHub')
    expect(screen.getByTestId('form-next')).toBeDisabled()
    m.ghNameFree.mockResolvedValue({ owner: 'orenk', name: 'new-idea-2', free: true })
    await userEvent.click(within(taken).getByRole('button', { name: 'Use new-idea-2' }))
    expect(screen.getByTestId('repo-name')).toHaveValue('new-idea-2')
    await waitFor(() => expect(screen.getByTestId('form-next')).toBeEnabled())
    expect(onNext).not.toHaveBeenCalled()
  })

  it('the org picker lists you and your organisations, and changes the check (R19)', async () => {
    setup()
    await screen.findByTestId('name-free')
    await userEvent.click(screen.getByTestId('owner-btn'))
    const list = screen.getByRole('listbox', { name: 'Owner' })
    expect(within(list).getByText('Your organisations')).toBeInTheDocument()
    await userEvent.click(within(list).getByTestId('owner-harbor-tools'))
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
    await waitFor(() => expect(m.ghNameFree).toHaveBeenCalledWith('harbor-tools', 'new-idea'))
  })

  it('starter files open on demand and go into the draft (R20)', async () => {
    const { onNext } = setup()
    await screen.findByTestId('name-free')
    expect(screen.queryByTestId('starter-files')).not.toBeInTheDocument()
    await userEvent.click(screen.getByTestId('starter-toggle'))
    await userEvent.selectOptions(screen.getByTestId('sf-gitignore'), 'Node')
    await userEvent.selectOptions(screen.getByTestId('sf-license'), 'MIT')
    await userEvent.click(screen.getByTestId('form-next'))
    expect(onNext).toHaveBeenCalledWith({
      owner: 'orenk', name: 'new-idea', visibility: 'private', description: '',
      starter: { readme: true, gitignore: 'Node', license: 'MIT' },
    })
  })

  it('public shows the secret-guard warning (R21)', async () => {
    setup({ kind: 'files' })
    await screen.findByTestId('name-free')
    expect(screen.queryByTestId('public-warning')).not.toBeInTheDocument()
    await userEvent.click(screen.getByTestId('vis-public'))
    expect(screen.getByTestId('public-warning')).toHaveTextContent('Public: anyone can read the code.')
    expect(screen.getByTestId('public-warning')).toHaveTextContent('secret guard lists every file in new-idea')
    expect(screen.getByTestId('form-next')).toHaveTextContent('Review files')
  })

  it('a name with a space is refused without asking GitHub', async () => {
    setup()
    await screen.findByTestId('name-free')
    m.ghNameFree.mockClear()
    await userEvent.clear(screen.getByTestId('repo-name'))
    await userEvent.type(screen.getByTestId('repo-name'), 'bad name')
    expect(screen.getByRole('alert')).toHaveTextContent('Use letters, digits')
    expect(screen.getByTestId('form-next')).toBeDisabled()
    expect(m.ghNameFree).not.toHaveBeenCalledWith('orenk', 'bad name')
  })

  it('public warning for an existing history says nothing is checked for secrets', async () => {
    setup({ kind: 'history' })
    await screen.findByTestId('name-free')
    await userEvent.click(screen.getByTestId('vis-public'))
    expect(screen.getByTestId('public-warning')).toHaveTextContent('nothing in it is checked for secrets')
    expect(screen.getByTestId('public-warning')).not.toHaveTextContent('secret guard')
  })

  it('opens with what was typed before (Back from the review)', async () => {
    setup({ initial: { owner: 'harbor-tools', name: 'other', visibility: 'public', description: 'Hi', starter: { readme: false, gitignore: 'None', license: 'None' } } })
    expect(await screen.findByTestId('name-free')).toHaveTextContent('harbor-tools/other is free')
    expect(screen.getByTestId('repo-name')).toHaveValue('other')
    expect(screen.getByTestId('repo-desc')).toHaveValue('Hi')
    expect(screen.getByTestId('vis-public')).toHaveAttribute('aria-pressed', 'true')
  })

  it('shows the start error and a disabled button while starting', async () => {
    setup({ error: 'GitHub said no.', starting: true })
    expect(await screen.findByTestId('form-error')).toHaveTextContent('GitHub said no.')
    expect(screen.getByTestId('form-next')).toBeDisabled()
  })
})
