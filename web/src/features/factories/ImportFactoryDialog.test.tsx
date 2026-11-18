import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { toast } from 'sonner'
import { ImportFactoryDialog, useImportFactoryDialog } from './ImportFactoryDialog'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), listFactories: vi.fn(), createFactory: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const summary = (name: string) => ({ name })

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue(makeList([
    makeRepo({ id: 'widgets', name: 'Widgets' }),
    makeRepo({ id: 'blog', name: 'Blog', position: 1 }),
    makeRepo({ id: 'gone', name: 'Gone', position: 2, state: 'missing' }),
  ]))
  m.listFactories.mockImplementation(async (repo: string) => (repo === 'blog' ? [summary('ship'), summary('default')] : [summary('default')]))
  useImportFactoryDialog.setState({ isOpen: true })
})

const page = () => renderApp(<ImportFactoryDialog />, { path: '/r/widgets/factories', route: '/r/:repo/factories' })

describe('ImportFactoryDialog', () => {
  it('imports the chosen factory, reports skipped files and navigates to it', async () => {
    m.createFactory.mockResolvedValue({ name: 'ship', import_skipped: ['agents/planner.md'] })
    const { router } = page()
    expect(await screen.findByTestId('import-form')).toBeInTheDocument()
    // source defaults to the first other healthy repo; its first factory is preselected
    await waitFor(() => expect(screen.getByTestId('import-name')).toHaveValue('ship'))
    await userEvent.click(screen.getByTestId('import-submit'))
    await waitFor(() => expect(m.createFactory).toHaveBeenCalledWith('widgets', { source: 'import', name: 'ship', from_repo: 'blog', from_factory: 'ship' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/r/widgets/f/ship'))
    expect(toast.success).toHaveBeenCalledWith('Imported ship', expect.objectContaining({ description: expect.stringContaining('agents/planner.md') }))
  })

  it('rejects a name that exists in the target repo', async () => {
    page()
    const name = await screen.findByTestId('import-name')
    await waitFor(() => expect(name).toHaveValue('ship'))
    await userEvent.clear(name)
    await userEvent.type(name, 'default')
    expect(await screen.findByRole('alert')).toHaveTextContent('already exists')
    expect(screen.getByTestId('import-submit')).toBeDisabled()
  })

  it('says so when there is no other repo', async () => {
    m.listRepos.mockResolvedValue(makeList([makeRepo({ id: 'widgets' })]))
    page()
    expect(await screen.findByTestId('import-no-sources')).toBeInTheDocument()
  })
})
