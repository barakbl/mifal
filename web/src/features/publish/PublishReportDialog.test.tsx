import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import { renderWithProviders } from '@/features/runs/testUtils'
import { PublishReportDialog } from './PublishReportDialog'
import { PublishPageButton } from './PublishPageButton'
import { defaultReportTitle, previewLines } from './reportText'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getPublishSettings: vi.fn(), publishReport: vi.fn(), downloadReport: vi.fn() } }
})
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>
const REPORT = '## Findings of the week\n\nThe **cache** is stale.\n\n- one\n- two\n'
const site = { settings: { mode: 'site', dir: 'public', base_url: null }, effective_mode: 'site', reason: null }

function open(markdown = REPORT) {
  return renderWithProviders(<PublishReportDialog repo="test" markdown={markdown} open onOpenChange={vi.fn()} />)
}

describe('reportText', () => {
  it('takes the first heading, else the first line, without marks', () => {
    expect(defaultReportTitle('\n## The **big** [one](https://x.test)\n\nbody')).toBe('The big one')
    expect(defaultReportTitle('first line\nsecond')).toBe('first line')
    expect(defaultReportTitle('   ')).toBe('Report')
  })
  it('previews the first non-empty lines', () => {
    expect(previewLines('a\n\nb\n\nc', 2)).toBe('a\nb')
  })
})

describe('PublishReportDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    m.getPublishSettings.mockResolvedValue(site)
  })

  it('starts with the heading as the title and shows the first lines and the public warning', async () => {
    open()
    expect(screen.getByTestId('report-title')).toHaveValue('Findings of the week')
    expect(screen.getByTestId('report-preview').textContent).toContain('The **cache** is stale.')
    expect(screen.getByText(/makes the whole message public/)).toBeInTheDocument()
  })

  it('publishes with the edited title and shows the ticket', async () => {
    m.publishReport.mockResolvedValue({ id: 'p1', issue: 12, target: 'reports/2026-12-18-mine', url: 'https://x.github.io/y/reports/2026-12-18-mine/' })
    open()
    await waitFor(() => expect(screen.getByTestId('report-publish')).toBeEnabled())
    await userEvent.clear(screen.getByTestId('report-title'))
    await userEvent.type(screen.getByTestId('report-title'), 'Mine')
    await userEvent.click(screen.getByTestId('report-publish'))
    expect(m.publishReport).toHaveBeenCalledWith('test', 'Mine', REPORT)
    expect(await screen.findByTestId('report-done')).toHaveTextContent('ticket #12')
  })

  it('disables "Publish to the site" with the reason in download mode, and Download still works', async () => {
    m.getPublishSettings.mockResolvedValue({ ...site, effective_mode: 'download', reason: 'The folder public/ does not exist on main.' })
    const click = vi.fn()
    const create = vi.fn(() => 'blob:x')
    Object.assign(URL, { createObjectURL: create, revokeObjectURL: vi.fn() })
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(click)
    m.downloadReport.mockResolvedValue({ blob: new Blob(['<html>']), filename: 'findings.html' })
    open()
    expect(await screen.findByTestId('report-reason')).toHaveTextContent('does not exist on main')
    expect(screen.getByTestId('report-publish')).toBeDisabled()
    await userEvent.click(screen.getByTestId('report-download'))
    await waitFor(() => expect(click).toHaveBeenCalled())
    expect(m.downloadReport).toHaveBeenCalledWith('test', 'Findings of the week', REPORT)
    expect(m.publishReport).not.toHaveBeenCalled()
  })

  it('shows a server error', async () => {
    m.publishReport.mockRejectedValue(new Error('A publish of reports/x is already running'))
    open()
    await waitFor(() => expect(screen.getByTestId('report-publish')).toBeEnabled())
    await userEvent.click(screen.getByTestId('report-publish'))
    expect(await screen.findByRole('alert')).toHaveTextContent('already running')
  })

  it('has 44 px controls on mobile and no fixed width, so it fits 360 px', async () => {
    open()
    for (const id of ['report-title', 'report-download', 'report-publish']) expect(screen.getByTestId(id).className).toMatch(/h-11/)
    expect(screen.getByTestId('report-form').className).toContain('min-w-0')
    expect(screen.getByTestId('report-preview').className).toMatch(/break-words/)
    expect(screen.getByTestId('report-form').outerHTML).not.toMatch(/\bw-\[\d+px\]|\bmin-w-\[\d+px\]/)
  })
})

describe('PublishPageButton', () => {
  it('is a 44 px menu on mobile whose item opens the dialog', async () => {
    m.getPublishSettings.mockResolvedValue(site)
    renderWithProviders(<PublishPageButton repo="test" markdown={REPORT} />)
    expect(screen.getByTestId('message-actions').className).toMatch(/size-11/)
    await userEvent.click(screen.getByTestId('message-actions'))
    await userEvent.click(await screen.findByRole('menuitem', { name: /Publish as page/ }))
    expect(await screen.findByTestId('report-form')).toBeInTheDocument()
  })
  it('renders nothing for an empty message', () => {
    const { container } = renderWithProviders(<PublishPageButton repo="test" markdown="  " />)
    expect(container.querySelector('[data-testid="message-actions"]')).toBeNull()
  })
})
