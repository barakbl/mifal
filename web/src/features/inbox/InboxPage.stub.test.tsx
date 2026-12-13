import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { makeAttention, makeItem } from './fixtures'
import InboxPage from './InboxPage'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getAttention: vi.fn(), resolveStub: vi.fn(), listRepos: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue(makeList([makeRepo()]))
  m.getAttention.mockResolvedValue(makeAttention([
    makeItem({
      id: 'st', kind: 'stub', action: 'stub_orphaned', issue_number: 7, title: 'Paginate', problem_key: 'stub:12',
      summary: '`web/src/lib/repo.ts:12` waited on #9, which was closed without merging.',
    }),
  ]))
})

const open = () => renderApp(<InboxPage />, { path: '/inbox', route: '/inbox' })

describe('InboxPage orphaned stubs', () => {
  it('shows the reason and the three actions', async () => {
    open()
    expect(await screen.findByTestId('inbox-summary')).toHaveTextContent('waited on #9, which was closed without merging')
    expect(screen.getByTestId('inbox-kind')).toHaveTextContent('Orphaned stub')
    expect(screen.getByRole('button', { name: 'Turn into a ticket' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Re-point' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Drop' })).toBeInTheDocument()
  })

  it('Turn into a ticket calls the server with the stub id', async () => {
    m.resolveStub.mockResolvedValue({ ok: true, message: 'follow-up #30' })
    open()
    await userEvent.click(await screen.findByRole('button', { name: 'Turn into a ticket' }))
    expect(m.resolveStub).toHaveBeenCalledWith('widgets', 12, { action: 'ticket', ticket: undefined, note: undefined })
    expect(await screen.findByTestId('inbox-result')).toHaveTextContent('follow-up #30')
  })

  it('Re-point asks for a ticket number first', async () => {
    m.resolveStub.mockResolvedValue({ ok: true, message: 'now waits on #40' })
    open()
    await userEvent.click(await screen.findByRole('button', { name: 'Re-point' }))
    const confirm = screen.getByTestId('stub-repoint-confirm')
    expect(confirm).toBeDisabled()
    await userEvent.type(screen.getByTestId('stub-ticket-input'), '40')
    await userEvent.click(confirm)
    expect(m.resolveStub).toHaveBeenCalledWith('widgets', 12, { action: 'repoint', ticket: 40, note: undefined })
    expect(await screen.findByTestId('inbox-result')).toHaveTextContent('now waits on #40')
  })

  it('Drop sends the note, and a refusal stays on the row', async () => {
    m.resolveStub.mockRejectedValue(new Error('stub 12 is dropped, not orphaned'))
    open()
    await userEvent.click(await screen.findByRole('button', { name: 'Drop' }))
    await userEvent.type(screen.getByTestId('stub-note-input'), 'fine as it is')
    await userEvent.click(screen.getByTestId('stub-drop-confirm'))
    expect(m.resolveStub).toHaveBeenCalledWith('widgets', 12, { action: 'drop', ticket: undefined, note: 'fine as it is' })
    expect(await screen.findByRole('alert')).toHaveTextContent('not orphaned')
  })

  it('Re-point focuses its input, controls the form and marks a refused ticket invalid', async () => {
    m.resolveStub.mockRejectedValue(new Error('Ticket 99 does not exist'))
    open()
    const toggle = await screen.findByRole('button', { name: 'Re-point' })
    await userEvent.click(toggle)
    const input = screen.getByLabelText('Ticket to wait on')
    expect(input).toHaveFocus()
    expect(toggle).toHaveAttribute('aria-controls', input.closest('form')!.id)
    expect(input).not.toHaveAttribute('aria-invalid')
    await userEvent.type(input, '99{Enter}')
    expect(await screen.findByRole('alert')).toHaveTextContent('Ticket 99 does not exist')
    expect(input).toHaveAttribute('aria-invalid', 'true')
    expect(input.getAttribute('aria-describedby')).toBe(screen.getByRole('alert').id)
  })
})
