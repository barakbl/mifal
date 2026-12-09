import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api } from '@/lib/api/client'
import { NewTicketDialog } from './NewTicketDialog'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { createIssue: vi.fn(), suggestBoard: vi.fn(), listWorkflows: vi.fn(), updateIssue: vi.fn(), draftChat: vi.fn() } }
})
// the real board is Excalidraw: a stub that can put an element on the scene and shows what the bot drew
vi.mock('@/components/whiteboard/LazyWhiteboard', () => ({
  LazyWhiteboard: ({ onChange, botOps, handleRef }: {
    onChange: (e: unknown[]) => void
    botOps?: { ops: unknown[] } | null
    handleRef?: { current: unknown }
  }) => (
    <div data-testid="whiteboard-stub">
      <button type="button" onClick={() => onChange([{ id: 'r1', type: 'rectangle', x: 0, y: 0, width: 10, height: 10 }])}>
        draw
      </button>
      <button
        type="button"
        onClick={() => {
          if (handleRef) handleRef.current = { exportPng: async () => 'x'.repeat(2_000_000) }
          onChange([{ id: 's1', type: 'freedraw', x: 0, y: 0, width: 10, height: 10 }])
        }}
      >
        scribble
      </button>
      <span data-testid="stub-ops">{botOps ? botOps.ops.length : 0}</span>
    </div>
  ),
}))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

function setup(onOpenChange = vi.fn()) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <TooltipProvider>
        <MemoryRouter initialEntries={['/r/test/w/default']}>
          <Routes>
            <Route path="/r/:repo/w/:workflow" element={<NewTicketDialog open onOpenChange={onOpenChange} />} />
          </Routes>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  )
  return { onOpenChange }
}

beforeEach(() => {
  vi.resetAllMocks()
})

describe('NewTicketDialog whiteboard', () => {
  it('the toggle opens the board next to the chat, with a Board tab', async () => {
    const user = userEvent.setup()
    setup()
    expect(screen.queryByTestId('ticket-board')).toBeNull()
    await user.click(screen.getByTestId('ticket-board-toggle'))
    expect(screen.getByTestId('ticket-board')).toBeVisible()
    expect(screen.getByTestId('ticket-chat')).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Board' })).toHaveAttribute('aria-selected', 'true')
    await user.click(screen.getByTestId('ticket-board-toggle'))
    expect(screen.getByTestId('ticket-board')).not.toBeVisible()
  })

  it('sends the board only when it has something on it', async () => {
    m.draftChat.mockResolvedValue({ reply: 'ok', proposal: null, board_ops: [] })
    const user = userEvent.setup()
    setup()
    await user.click(screen.getByTestId('ticket-board-toggle'))
    await user.type(screen.getByTestId('ticket-chat-input'), 'one{Enter}')
    await waitFor(() => expect(m.draftChat).toHaveBeenCalledTimes(1))
    expect(m.draftChat.mock.calls[0][1]).not.toHaveProperty('board')
    await screen.findByText('ok')
    await user.click(screen.getByText('draw'))
    await user.type(screen.getByTestId('ticket-chat-input'), 'two{Enter}')
    await waitFor(() => expect(m.draftChat).toHaveBeenCalledTimes(2))
    expect(m.draftChat.mock.calls[1][1].board.elements).toEqual([
      expect.objectContaining({ id: 'r1', type: 'rectangle' }),
    ])
  })

  it('applies the planner\'s board ops, opening the board and noting it in the chat', async () => {
    m.draftChat.mockResolvedValue({
      reply: 'Sketched it', proposal: null,
      board_ops: [{ kind: 'rect', id: 'a', text: 'A' }, { kind: 'ellipse', id: 'b' }],
    })
    const user = userEvent.setup()
    setup()
    await user.click(screen.getByTestId('ticket-chat-toggle'))
    await user.type(screen.getByTestId('ticket-chat-input'), 'draw it{Enter}')
    expect(await screen.findByTestId('stub-ops')).toHaveTextContent('2')
    expect(screen.getByTestId('ticket-chat-drew')).toHaveTextContent('drew 2 items')
  })

  it('Cmd+Enter inside the board does not save', async () => {
    const user = userEvent.setup()
    setup()
    await user.type(screen.getByTestId('ticket-title'), 'T')
    await user.click(screen.getByTestId('ticket-board-toggle'))
    await user.click(screen.getByText('draw'))
    await user.keyboard('{Meta>}{Enter}{/Meta}')
    expect(m.createIssue).not.toHaveBeenCalled()
  })

  it('closing the board while the chat is open leaves the chat pane selected', async () => {
    const user = userEvent.setup()
    setup()
    await user.click(screen.getByTestId('ticket-chat-toggle'))
    await user.click(screen.getByTestId('ticket-board-toggle'))
    await user.click(screen.getByTestId('ticket-board-toggle'))
    expect(screen.getByRole('tab', { name: 'Planner chat' })).toHaveAttribute('aria-selected', 'true')
  })

  it('asks before discarding a board with drawings on it', async () => {
    const user = userEvent.setup()
    const { onOpenChange } = setup()
    await user.click(screen.getByTestId('ticket-board-toggle'))
    await user.click(screen.getByText('draw'))
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(onOpenChange).not.toHaveBeenCalled()
    expect(await screen.findByText('The ticket and your whiteboard will be lost.')).toBeVisible()
  })

  it('drops a board picture that is too big for the server and still sends the elements', async () => {
    m.draftChat.mockResolvedValue({ reply: 'ok', proposal: null, board_ops: [] })
    const user = userEvent.setup()
    setup()
    await user.click(screen.getByTestId('ticket-board-toggle'))
    await user.click(screen.getByText('scribble'))
    await user.type(screen.getByTestId('ticket-chat-input'), 'look{Enter}')
    await waitFor(() => expect(m.draftChat).toHaveBeenCalledTimes(1))
    const board = m.draftChat.mock.calls[0][1].board
    expect(board.elements).toHaveLength(1)
    expect(board).not.toHaveProperty('image_png_b64')
  })
})

describe('NewTicketDialog create that could not be placed', () => {
  async function toBoardStep(user: ReturnType<typeof userEvent.setup>) {
    m.listWorkflows.mockResolvedValue([{ meta: { id: 'default', name: 'Default' }, active_version: 1 }])
    m.suggestBoard.mockResolvedValue({ suggestion: null })
    await user.type(screen.getByTestId('ticket-title'), 'A ticket')
    await user.type(screen.getByLabelText('Acceptance criterion 1'), 'works')
    await user.click(screen.getByTestId('ticket-choose-board'))
  }

  it('says the ticket exists, with Open / Triage actions and no Save', async () => {
    const { HttpError } = await import('@/lib/api/client')
    m.createIssue.mockRejectedValue(new HttpError(404, 'Created issue #584, but could not assign it to default: x', {
      detail: 'Created issue #584, but could not assign it to default: x', reason: 'created_not_placed',
      number: 584, url: 'https://github.com/o/r/issues/584', board: 'default',
    }))
    const user = userEvent.setup()
    setup()
    await toBoardStep(user)
    await user.click(await screen.findByTestId('ticket-save-untriaged'))
    const alert = await screen.findByTestId('ticket-created-not-placed')
    expect(alert).toHaveTextContent("Created #584, but couldn't assign it to default")
    expect(screen.getByTestId('created-open')).toHaveAttribute('href', 'https://github.com/o/r/issues/584')
    expect(screen.getByTestId('created-triage')).toBeInTheDocument()
    expect(screen.getByTestId('created-retry')).toBeInTheDocument()
    for (const id of ['ticket-save-untriaged', 'ticket-save-backlog', 'ticket-save-start']) expect(screen.queryByTestId(id)).toBeNull()
    expect(m.createIssue).toHaveBeenCalledTimes(1)
  })

  it('a second click on Save while the first create is pending sends nothing', async () => {
    m.createIssue.mockReturnValue(new Promise(() => {}))
    const user = userEvent.setup()
    setup()
    await toBoardStep(user)
    const save = await screen.findByTestId('ticket-save-untriaged')
    await user.dblClick(save)
    await user.click(save)
    expect(m.createIssue).toHaveBeenCalledTimes(1)
  })
})
