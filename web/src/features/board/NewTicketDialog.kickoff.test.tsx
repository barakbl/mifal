import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api } from '@/lib/api/client'
import type { WorkflowSummary, WorkflowTemplateInfo } from '@/lib/api/types'
import { RepoScope } from '@/lib/repo'
import { NewTicketDialog } from './NewTicketDialog'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      createIssue: vi.fn(), suggestBoard: vi.fn(), listWorkflows: vi.fn(), draftChat: vi.fn(), activeSkills: vi.fn(),
      listWorkflowTemplates: vi.fn(), createWorkflow: vi.fn(), publishWorkflow: vi.fn(),
    },
  }
})
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const BOARDS = [{ meta: { id: 'dev', name: 'Development', description: '', type: 'dev', active_version: 1 } }] as unknown as WorkflowSummary[]
const TEMPLATE = { type: 'design', id: 'feature-design', name: 'Feature design', description: 'd', order: 1, node_count: 3, graph: { nodes: [], edges: [] } } as unknown as WorkflowTemplateInfo

function setup(onOpenChange = vi.fn()) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <TooltipProvider>
        <MemoryRouter>
          <RepoScope repo="new-idea">
            <NewTicketDialog open onOpenChange={onOpenChange} kickoff={{ text: 'A pantry list', name: 'new-idea' }} />
          </RepoScope>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  )
  return { onOpenChange }
}

async function toChoices(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByTestId('ticket-title'), 'Pantry list')
  await user.type(screen.getByLabelText('Acceptance criterion 1'), 'Works')
  await user.click(screen.getByTestId('ticket-choose-board'))
  await screen.findByTestId('kickoff-choices')
}

beforeEach(() => {
  vi.resetAllMocks()
  m.listWorkflows.mockResolvedValue(BOARDS)
  m.suggestBoard.mockResolvedValue({ suggestion: null })
  m.activeSkills.mockResolvedValue([])
  m.draftChat.mockResolvedValue({ reply: 'What does it store?', proposal: null, board_ops: [], split: null, questions: null })
  m.listWorkflowTemplates.mockResolvedValue([TEMPLATE])
  m.createIssue.mockResolvedValue({ number: 1, url: '', started: false, workflow: 'dev' })
})

describe('NewTicketDialog kickoff', () => {
  it('opens on the planner chat with the typed text already sent (R37)', async () => {
    setup()
    await waitFor(() => expect(m.draftChat).toHaveBeenCalledTimes(1))
    expect(m.draftChat.mock.calls[0][0]).toBe('new-idea')
    expect(m.draftChat.mock.calls[0][1].messages).toEqual([{ role: 'user', content: 'A pantry list' }])
    expect(await screen.findByTestId('ticket-chat')).toBeInTheDocument()
  })

  it('Run now starts the ticket on the development board (R38)', async () => {
    const user = userEvent.setup()
    const { onOpenChange } = setup()
    await toChoices(user)
    expect(screen.getByTestId('kickoff-choice-design')).toBeInTheDocument()
    await user.click(screen.getByTestId('kickoff-save'))
    await waitFor(() => expect(m.createIssue).toHaveBeenCalled())
    expect(m.createIssue.mock.calls[0][1]).toMatchObject({ start: true, workflow: 'dev' })
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  })

  it('Leave it in Backlog saves without starting', async () => {
    const user = userEvent.setup()
    setup()
    await toChoices(user)
    await user.click(screen.getByTestId('kickoff-choice-backlog'))
    expect(screen.getByTestId('kickoff-save')).toHaveTextContent('Done')
    await user.click(screen.getByTestId('kickoff-save'))
    await waitFor(() => expect(m.createIssue).toHaveBeenCalled())
    expect(m.createIssue.mock.calls[0][1]).toMatchObject({ start: false, workflow: 'dev' })
  })

  it('Feature design installs the template, then saves on that board', async () => {
    const user = userEvent.setup()
    m.createWorkflow.mockResolvedValue({})
    m.publishWorkflow.mockResolvedValue({})
    setup()
    await toChoices(user)
    await user.click(screen.getByTestId('kickoff-choice-design'))
    expect(screen.getByTestId('kickoff-save')).toHaveTextContent('Open in Feature design')
    await user.click(screen.getByTestId('kickoff-save'))
    await waitFor(() => expect(m.createIssue).toHaveBeenCalled())
    expect(m.createWorkflow.mock.calls[0][1]).toMatchObject({ source: 'template', template: 'feature-design', type: 'design' })
    expect(m.publishWorkflow.mock.calls[0][2]).toMatchObject({ activate: true })
    expect(m.createIssue.mock.calls[0][1]).toMatchObject({ start: false, workflow: 'feature-design' })
  })

  it('hides Feature design when the server has no design template', async () => {
    const user = userEvent.setup()
    m.listWorkflowTemplates.mockResolvedValue([])
    setup()
    await toChoices(user)
    expect(screen.queryByTestId('kickoff-choice-design')).not.toBeInTheDocument()
    expect(screen.getByTestId('kickoff-choice-run')).toBeChecked()
  })

  it('a retry after a failed publish does not create the workflow again', async () => {
    const user = userEvent.setup()
    m.createWorkflow.mockResolvedValue({})
    m.publishWorkflow.mockRejectedValueOnce(new Error('boom')).mockResolvedValue({})
    setup()
    await toChoices(user)
    await user.click(screen.getByTestId('kickoff-choice-design'))
    await user.click(screen.getByTestId('kickoff-save'))
    await screen.findByTestId('kickoff-error')
    expect(m.createWorkflow).toHaveBeenCalledTimes(1)
    // after the first try the server lists the half-made workflow (no active version yet)
    m.listWorkflows.mockResolvedValue([
      ...BOARDS,
      { meta: { id: 'feature-design', name: 'Feature design', description: '', type: 'design', active_version: null } },
    ])
    await user.click(screen.getByTestId('kickoff-save'))
    await waitFor(() => expect(m.createIssue).toHaveBeenCalled())
    expect(m.createWorkflow).toHaveBeenCalledTimes(1)
    expect(m.publishWorkflow).toHaveBeenCalledTimes(2)
    expect(m.createIssue.mock.calls[0][1]).toMatchObject({ workflow: 'feature-design' })
  })

  it('a failed install says so and saves nothing', async () => {
    const user = userEvent.setup()
    m.createWorkflow.mockRejectedValue(new Error('boom'))
    setup()
    await toChoices(user)
    await user.click(screen.getByTestId('kickoff-choice-design'))
    await user.click(screen.getByTestId('kickoff-save'))
    expect(await screen.findByTestId('kickoff-error')).toHaveTextContent('Nothing was saved')
    expect(m.createIssue).not.toHaveBeenCalled()
  })
})
