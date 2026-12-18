// The Publish dialog (docs/design-studio.md, "Published demos"): the public warning, the download mode, the states, the ZIP.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { PublishedDemo, PublishSettingsView, StudioState } from '@/lib/api/types'
import { PublishDialog } from './PublishDialog'
import { VersionsCard } from './VersionsCard'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getDesign: vi.fn(), getPublishSettings: vi.fn(), getPublished: vi.fn(), publishDemo: vi.fn(), downloadDemoZip: vi.fn(), unpublishDemo: vi.fn() } }
})
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const studio = (over: Partial<StudioState> = {}): StudioState => ({
  ticket: '9', seq: 1, status: 'waiting', stage: 'Design studio', budget_usd: 5, spent_usd: 1, remaining_usd: 4, paused: false,
  jobs: [], options: [{ id: 'a', versions: ['v1', 'v2', 'v3'] }, { id: 'b', versions: ['v1'] }], ...over,
})
const settings = (over: Partial<PublishSettingsView> = {}): PublishSettingsView => ({
  settings: { mode: 'site', dir: 'public', base_url: 'https://x.github.io/r/' }, effective_mode: 'site', reason: null, ...over,
})
const published = (over: Partial<PublishedDemo> = {}): PublishedDemo => ({
  option: 'a', version: '3', url: 'https://x.github.io/r/demos/9-x/a/3/', state: 'live', publish_id: 'p1', error: null, removing: false, ...over,
})

function setup(list: PublishedDemo[] = [], view = settings(), option = 'a', version = 'v3', design: StudioState | Promise<StudioState> = studio()) {
  m.getDesign.mockReturnValue(Promise.resolve(design))
  m.getPublishSettings.mockResolvedValue(view)
  m.getPublished.mockResolvedValue({ published: list, folder_url: 'https://x.github.io/r/demos/9-x/' })
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>
      <MemoryRouter initialEntries={['/r/test']}>
        <Routes><Route path="/r/:repo" element={<PublishDialog open onOpenChange={() => undefined} number={9} option={option} version={version} />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => { vi.clearAllMocks() })

describe('PublishDialog', () => {
  it('starts with the shown option and version, says the link is public and shows where it will be', async () => {
    setup([], settings(), 'a', 'v2')
    expect(await screen.findByTestId('publish-warning')).toHaveTextContent('Anyone with the link can open it.')
    expect(screen.getByTestId('publish-option')).toHaveValue('a')
    expect(screen.getByTestId('publish-version')).toHaveValue('v2')
    await waitFor(() => expect(screen.getByTestId('publish-url')).toHaveTextContent('https://x.github.io/r/demos/9-x/a/2/'))
    expect(screen.getByTestId('publish-site')).toBeEnabled()
    expect(screen.getByTestId('publish-zip')).toBeEnabled()
  })

  it('disables "Publish to the site" with the reason in download mode, and still offers the ZIP', async () => {
    setup([], settings({ effective_mode: 'download', reason: 'The folder public/ does not exist on main.' }))
    expect(await screen.findByTestId('publish-site-reason')).toHaveTextContent('The folder public/ does not exist on main.')
    expect(screen.getByTestId('publish-site')).toBeDisabled()
    expect(screen.getByTestId('publish-zip')).toBeEnabled()
    expect(screen.queryByTestId('publish-warning')).toBeNull()
  })

  it('publishes the chosen version to the site', async () => {
    m.publishDemo.mockResolvedValue({ id: 'p1', issue: 12, target: 'demos/9-x/b/1', url: null })
    setup()
    const user = userEvent.setup()
    await user.selectOptions(await screen.findByTestId('publish-option'), 'b')
    expect(screen.getByTestId('publish-version')).toHaveValue('v1')
    await user.click(screen.getByTestId('publish-site'))
    await waitFor(() => expect(m.publishDemo).toHaveBeenCalledWith('test', 9, 'b', 'v1'))
  })

  it('shows a publish that is running and does not offer it again', async () => {
    setup([published({ state: 'publishing' })])
    expect(await screen.findByTestId('publish-status')).toHaveAttribute('data-state', 'publishing')
    expect(screen.getByTestId('publish-site')).toBeDisabled()
  })

  it('shows live with the link and Copy link', async () => {
    setup([published()])
    expect(await screen.findByTestId('publish-link')).toHaveAttribute('href', 'https://x.github.io/r/demos/9-x/a/3/')
    expect(screen.getByTestId('copy-link')).toBeInTheDocument()
    expect(screen.getByTestId('publish-site')).toHaveTextContent('Published')
  })

  it('shows a failed publish with its reason and lets it be started again', async () => {
    setup([published({ state: 'failed', error: 'The change touches x' })])
    const status = await screen.findByTestId('publish-status')
    expect(status).toHaveAttribute('data-state', 'failed')
    expect(status).toHaveTextContent('The change touches x')
    expect(screen.getByTestId('publish-site')).toBeEnabled()
    expect(screen.getByTestId('publish-site')).toHaveTextContent('Publish again')
  })

  it('downloads the ZIP of the chosen version', async () => {
    m.downloadDemoZip.mockResolvedValue({ blob: new Blob(['x']), name: '9-x-a-v3.zip' })
    URL.createObjectURL = vi.fn(() => 'blob:x')
    URL.revokeObjectURL = vi.fn()
    setup()
    await userEvent.setup().click(await screen.findByTestId('publish-zip'))
    await waitFor(() => expect(m.downloadDemoZip).toHaveBeenCalledWith('test', 9, 'a', 'v3'))
  })

  it('says so when the ZIP or the publish fails', async () => {
    m.downloadDemoZip.mockRejectedValue(new Error('Could not build the package'))
    m.publishDemo.mockRejectedValue(new Error('A publish of demos/9-x/a/3 is already running'))
    setup()
    const user = userEvent.setup()
    await user.click(await screen.findByTestId('publish-zip'))
    expect(await screen.findByTestId('publish-zip-error')).toHaveTextContent('Could not build the package')
    await user.click(screen.getByTestId('publish-site'))
    expect(await screen.findByTestId('publish-site-error')).toHaveTextContent('already running')
  })

  it('has a loading state', async () => {
    setup([], settings(), 'a', 'v3', new Promise(() => undefined))
    expect(await screen.findByTestId('publish-loading')).toBeInTheDocument()
  })

  it('has an error state', async () => {
    setup([], settings(), 'a', 'v3', Promise.reject(new Error('no design')))
    expect(await screen.findByTestId('publish-error')).toBeInTheDocument()
  })

  it('has an empty state when no version is built', async () => {
    setup([], settings(), 'a', 'v1', studio({ options: [] }))
    expect(await screen.findByTestId('publish-empty')).toBeInTheDocument()
  })
})

describe('VersionsCard with published versions', () => {
  const metas = [{ id: 'v1' }, { id: 'v2' }].map((v) => ({ ...v, kind: 'build', from_version: null, job: 'j', cost_usd: 0, summary: '', unreached: [], shots_checked: false, created_at: '' }))

  it('marks a published version and unpublishes it after a confirmation', async () => {
    const onUnpublish = vi.fn()
    render(
      <MemoryRouter>
        <VersionsCard number={9} option="a" versions={['v1', 'v2']} metas={metas as never} editable restoring={false} onRestore={() => undefined}
          published={[published({ version: '1' }), published({ version: '2', state: 'publishing' })]} onUnpublish={onUnpublish} />
      </MemoryRouter>,
    )
    expect(screen.getByTestId('published-v1')).toHaveTextContent('Published')
    expect(screen.getByTestId('published-v2')).toHaveTextContent('Publishing')
    expect(screen.getByTestId('unpublish-v2')).toBeDisabled()
    const user = userEvent.setup()
    await user.click(screen.getByTestId('unpublish-v1'))
    expect(onUnpublish).not.toHaveBeenCalled()
    await user.click(screen.getByTestId('unpublish-yes-v1'))
    expect(onUnpublish).toHaveBeenCalledWith('v1')
  })

  it('has no Unpublish for a version that is not published or is being removed', () => {
    render(
      <MemoryRouter>
        <VersionsCard number={9} option="a" versions={['v1', 'v2']} metas={metas as never} editable restoring={false} onRestore={() => undefined}
          published={[published({ version: '2', removing: true })]} onUnpublish={() => undefined} />
      </MemoryRouter>,
    )
    expect(screen.queryByTestId('unpublish-v1')).toBeNull()
    expect(screen.queryByTestId('unpublish-v2')).toBeNull()
    expect(screen.getByTestId('published-v2')).toHaveTextContent('Removing')
  })
})
