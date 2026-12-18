import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api, HttpError } from '@/lib/api/client'
import { PublishShotsDialog, PUBLIC_WARNING } from './PublishShotsDialog'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getPublishSettings: vi.fn(), publishShots: vi.fn(), shotsZip: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>
const view = (mode: 'site' | 'download', reason: string | null = null) => ({
  settings: { mode, dir: 'public', base_url: null }, effective_mode: mode, reason,
})

function renderDialog() {
  const onOpenChange = vi.fn()
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>
      <MemoryRouter initialEntries={['/r/test']}>
        <Routes><Route path="/r/:repo" element={<PublishShotsDialog number={1014} open onOpenChange={onOpenChange} />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return { onOpenChange }
}

describe('PublishShotsDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    URL.createObjectURL = vi.fn(() => 'blob:x')
    URL.revokeObjectURL = vi.fn()
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  })

  it('idle: both choices, the public warning, 44 px controls and a dialog that fits 360 px', async () => {
    m.getPublishSettings.mockResolvedValue(view('site'))
    renderDialog()
    const site = await screen.findByTestId('publish-shots-site')
    await waitFor(() => expect(site).toBeEnabled())
    expect(screen.getByTestId('publish-shots-warning')).toHaveTextContent(PUBLIC_WARNING)
    for (const el of [site, screen.getByTestId('publish-shots-zip'), screen.getByTestId('publish-shots-close')]) {
      expect(el.className).toContain('min-h-11')
    }
    expect(screen.getByTestId('publish-shots-dialog').className).toContain('max-w-[calc(100%-2rem)]')
  })

  it('download mode: the site choice is off with the reason, the ZIP stays on', async () => {
    m.getPublishSettings.mockResolvedValue(view('download', 'The repo has no public/ folder on main.'))
    renderDialog()
    await waitFor(() => expect(screen.getByTestId('publish-shots-reason')).toHaveTextContent('no public/ folder'))
    expect(screen.getByTestId('publish-shots-site')).toBeDisabled()
    expect(screen.getByTestId('publish-shots-zip')).toBeEnabled()
  })

  it('busy: both choices are off while the publish starts; done: shows the target and the URL', async () => {
    m.getPublishSettings.mockResolvedValue(view('site'))
    let finish!: (v: unknown) => void
    m.publishShots.mockReturnValue(new Promise((res) => { finish = res }))
    renderDialog()
    const site = await screen.findByTestId('publish-shots-site')
    await waitFor(() => expect(site).toBeEnabled())
    await userEvent.click(site)
    await waitFor(() => expect(screen.getByTestId('publish-shots-zip')).toBeDisabled())
    expect(site).toBeDisabled()
    finish({ id: 'p1', issue: 1103, target: 'tickets/1014/shots', url: 'https://x.github.io/r/tickets/1014/shots/' })
    expect(await screen.findByTestId('publish-shots-done')).toHaveTextContent('tickets/1014/shots')
    expect(screen.getByTestId('publish-shots-done')).toHaveTextContent('#1103')
    expect(screen.getByRole('link', { name: /x\.github\.io/ })).toHaveAttribute('href', 'https://x.github.io/r/tickets/1014/shots/')
  })

  it('error: the server message is shown and the choices come back', async () => {
    m.getPublishSettings.mockResolvedValue(view('site'))
    m.publishShots.mockRejectedValue(new HttpError(409, 'A publish of tickets/1014/shots is already running'))
    renderDialog()
    const site = await screen.findByTestId('publish-shots-site')
    await waitFor(() => expect(site).toBeEnabled())
    await userEvent.click(site)
    expect(await screen.findByTestId('publish-shots-error')).toHaveTextContent('already running')
    expect(site).toBeEnabled()
  })

  it('Download ZIP saves the file', async () => {
    m.getPublishSettings.mockResolvedValue(view('download', 'no folder'))
    m.shotsZip.mockResolvedValue({ blob: new Blob(['z']), name: 'shots-1014.zip' })
    renderDialog()
    await userEvent.click(await screen.findByTestId('publish-shots-zip'))
    expect(await screen.findByTestId('publish-shots-zipped')).toBeInTheDocument()
    expect(m.shotsZip).toHaveBeenCalledWith('test', 1014)
    expect(URL.createObjectURL).toHaveBeenCalled()
  })

  it('closing forgets the last error, so a reopened dialog starts clean', async () => {
    m.getPublishSettings.mockResolvedValue(view('site'))
    m.publishShots.mockRejectedValue(new HttpError(409, 'already running'))
    const { onOpenChange } = renderDialog()
    const site = await screen.findByTestId('publish-shots-site')
    await waitFor(() => expect(site).toBeEnabled())
    await userEvent.click(site)
    expect(await screen.findByTestId('publish-shots-error')).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('publish-shots-close'))
    expect(onOpenChange).toHaveBeenCalledWith(false)
    await waitFor(() => expect(screen.queryByTestId('publish-shots-error')).not.toBeInTheDocument())
  })
})
