import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { toast } from 'sonner'
import { api, HttpError } from '@/lib/api/client'
import { SendBackDialog } from './SendBackDialog'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { sendBack: vi.fn() } }
})
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

function renderDialog(props: Partial<React.ComponentProps<typeof SendBackDialog>> = {}) {
  const onClose = vi.fn()
  const onSent = vi.fn()
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { mutations: { retry: false } } })}>
      <MemoryRouter initialEntries={['/r/test']}>
        <Routes>
          <Route path="/r/:repo" element={<SendBackDialog number={7} pr={201} onClose={onClose} onSent={onSent} {...props} />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return { onClose, onSent }
}

beforeEach(() => vi.resetAllMocks())

describe('SendBackDialog', () => {
  it('explains what happens and needs a note', async () => {
    renderDialog()
    expect(screen.getByTestId('send-back-explain')).toHaveTextContent('Starts a new run on the same branch and PR #201')
    expect(screen.getByTestId('send-back-confirm')).toBeDisabled()
    await userEvent.type(screen.getByTestId('send-back-note'), '   ')
    expect(screen.getByTestId('send-back-confirm')).toBeDisabled()
    await userEvent.type(screen.getByTestId('send-back-note'), 'change X')
    expect(screen.getByTestId('send-back-confirm')).toBeEnabled()
    expect(screen.getByTestId('send-back-count')).toHaveTextContent('8 / 5000')
  })

  it('starts with the findings left when it is given them (One more round)', () => {
    renderDialog({ initialNote: '- [blocking] left' })
    expect(screen.getByTestId('send-back-note')).toHaveValue('- [blocking] left\n\n')
  })

  it('sends the trimmed note and reports the run', async () => {
    m.sendBack.mockResolvedValue({ seq: 2 })
    const { onClose, onSent } = renderDialog()
    await userEvent.type(screen.getByTestId('send-back-note'), ' change X ')
    await userEvent.click(screen.getByTestId('send-back-confirm'))
    await waitFor(() => expect(m.sendBack).toHaveBeenCalledWith('test', 7, 'change X'))
    await waitFor(() => expect(onSent).toHaveBeenCalledWith({ seq: 2 }))
    expect(onClose).toHaveBeenCalled()
  })

  it('adds an Open run action to the toast when the caller asks for it', async () => {
    m.sendBack.mockResolvedValue({ seq: 3 })
    const onOpenRun = vi.fn()
    renderDialog({ onOpenRun })
    await userEvent.type(screen.getByTestId('send-back-note'), 'change X')
    await userEvent.click(screen.getByTestId('send-back-confirm'))
    await waitFor(() => expect(toast.success).toHaveBeenCalled())
    const opts = vi.mocked(toast.success).mock.calls[0][1] as { action: { label: string; onClick: () => void } }
    expect(opts.action.label).toBe('Open run')
    opts.action.onClick()
    expect(onOpenRun).toHaveBeenCalledWith({ seq: 3 })
  })

  it('starts the note with the failure summary after a failed merge', () => {
    renderDialog({ failure: 'Merge failed: 2 tests failed after the rebase.' })
    expect(screen.getByTestId('send-back-note')).toHaveValue('The merge failed: Merge failed: 2 tests failed after the rebase.\n\n')
    expect(screen.getByTestId('send-back-confirm')).toBeEnabled()
  })

  it("shows the server's reason inline and keeps the note", async () => {
    m.sendBack.mockRejectedValue(new HttpError(409, 'The pull request of #7 is not open (merged or closed)'))
    const { onClose } = renderDialog()
    await userEvent.type(screen.getByTestId('send-back-note'), 'change X')
    await userEvent.click(screen.getByTestId('send-back-confirm'))
    expect(await screen.findByTestId('send-back-error')).toHaveTextContent('not open')
    expect(screen.getByTestId('send-back-note')).toHaveValue('change X')
    expect(onClose).not.toHaveBeenCalled()
  })
})
