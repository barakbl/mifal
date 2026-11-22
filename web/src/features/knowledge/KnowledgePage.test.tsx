import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import type { KnowledgeItem } from '@/lib/api/types'
import KnowledgePage from './KnowledgePage'
import { item, profileView, view } from './testData'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))
vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      listRepos: vi.fn(), getKnowledge: vi.fn(), getProfile: vi.fn(), listEnvCandidates: vi.fn(), updateKnowledge: vi.fn(),
      approveKnowledge: vi.fn(), rejectKnowledge: vi.fn(), openClaudeMdPr: vi.fn(), explore: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const A = item({ id: 'a', title: 'Run tests with uv' })
const B = item({ id: 'b', title: 'Deploy notes', destination: 'memory', suggested_destination: 'memory', section: null, memory_type: 'reference', body_md: 'Deploys go through `make ship`.' })

function renderPage(items: KnowledgeItem[] = [A, B], over = {}) {
  m.getKnowledge.mockResolvedValue(view(items, over))
  return renderApp(<KnowledgePage />, { path: '/r/widgets/knowledge', route: '/r/:repo/knowledge' })
}

/** A tiny stateful server behind the mocks, so refetches after a mutation see its effect. */
function statefulServer(initial: KnowledgeItem[]) {
  let items = initial
  const patch = (id: string, f: (i: KnowledgeItem) => KnowledgeItem) => { items = items.map((i) => (i.id === id ? f(i) : i)) }
  m.getKnowledge.mockImplementation(async () => view(items))
  m.updateKnowledge.mockImplementation(async (_r: string, id: string, p: object) => { patch(id, (i) => ({ ...i, ...p })); return {} })
  m.rejectKnowledge.mockImplementation(async (_r: string, id: string) => { patch(id, (i) => ({ ...i, status: 'rejected' })); return {} })
  return renderApp(<KnowledgePage />, { path: '/r/widgets/knowledge', route: '/r/:repo/knowledge' })
}

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  Element.prototype.scrollIntoView = vi.fn()
  m.listRepos.mockResolvedValue(makeList([makeRepo()]))
  m.getProfile.mockResolvedValue(profileView())
  m.listEnvCandidates.mockResolvedValue([])
})

describe('Knowledge inbox', () => {
  it('shows pending items with markdown, destination, section and source link', async () => {
    renderPage()
    const card = await screen.findByTestId('item-a')
    expect(within(card).getByRole('heading', { name: 'Run tests with uv' })).toBeInTheDocument()
    expect(within(card).getByText('uv run pytest').tagName).toBe('CODE')
    expect(within(card).getByRole('radio', { name: /CLAUDE\.md/ })).toBeChecked()
    expect(within(card).getByTestId('item-section')).toHaveTextContent('Testing')
    expect(within(screen.getByTestId('item-b')).getByTestId('item-type')).toHaveTextContent('Reference')
    expect(within(card).getByTestId('item-source')).toHaveAttribute('href', '/r/widgets/runs/174/1#step-05-coder')
    expect(screen.getByTestId('tab-count-pending')).toHaveTextContent('2')
    expect(screen.getByTestId('memory-note')).toHaveTextContent('/home/me/.claude/projects/-x/memory')
  })

  it('warns when CLAUDE.md is chosen in a public repo, not otherwise', async () => {
    renderPage([A, B], { repo_public: true })
    expect(await within(await screen.findByTestId('item-a')).findByTestId('public-warning')).toHaveTextContent('This repo is public')
    expect(within(screen.getByTestId('item-b')).queryByTestId('public-warning')).not.toBeInTheDocument()
  })

  it('flipping the destination patches the item optimistically, with a default section', async () => {
    statefulServer([A, B])
    const card = await screen.findByTestId('item-b')
    await userEvent.click(within(card).getByRole('radio', { name: /CLAUDE\.md/ }))
    expect(m.updateKnowledge).toHaveBeenCalledWith('widgets', 'b', { destination: 'claude_md', section: 'Notes' })
    expect(await within(screen.getByTestId('item-b')).findByTestId('item-section')).toHaveTextContent('Notes')
    expect(within(screen.getByTestId('item-b')).getByTestId('item-flipped')).toHaveTextContent('Agent suggested Memory')
  })

  it('changes the section and memory type from the selects', async () => {
    m.updateKnowledge.mockResolvedValue({})
    renderPage()
    await userEvent.click(await within(await screen.findByTestId('item-a')).findByTestId('item-section'))
    await userEvent.click(await screen.findByRole('option', { name: 'Gotchas' }))
    expect(m.updateKnowledge).toHaveBeenCalledWith('widgets', 'a', { section: 'Gotchas' })
    await userEvent.click(within(screen.getByTestId('item-b')).getByTestId('item-type'))
    await userEvent.click(await screen.findByRole('option', { name: /Feedback/ }))
    expect(m.updateKnowledge).toHaveBeenCalledWith('widgets', 'b', { memory_type: 'feedback' })
  })

  it('edits title and body inline', async () => {
    statefulServer([A, B])
    const card = await screen.findByTestId('item-a')
    await userEvent.click(within(card).getByTestId('item-edit-btn'))
    const title = within(card).getByTestId('edit-title')
    await userEvent.clear(title)
    await userEvent.type(title, 'Use uv')
    await userEvent.click(within(card).getByTestId('edit-save'))
    expect(m.updateKnowledge).toHaveBeenCalledWith('widgets', 'a', { title: 'Use uv', body_md: A.body_md })
    expect(await screen.findByRole('heading', { name: 'Use uv' })).toBeInTheDocument()
    expect(screen.queryByTestId('item-edit')).not.toBeInTheDocument()
  })

  it('Escape cancels an edit and an empty title blocks saving', async () => {
    renderPage()
    const card = await screen.findByTestId('item-a')
    await userEvent.click(within(card).getByTestId('item-edit-btn'))
    await userEvent.clear(within(card).getByTestId('edit-title'))
    expect(within(card).getByTestId('edit-save')).toBeDisabled()
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByTestId('item-edit')).not.toBeInTheDocument()
    expect(m.updateKnowledge).not.toHaveBeenCalled()
  })

  it('approve moves the item out of Pending optimistically and calls the API', async () => {
    let resolve!: (v: KnowledgeItem) => void
    m.approveKnowledge.mockReturnValue(new Promise((r) => { resolve = r }))
    renderPage()
    await userEvent.click(within(await screen.findByTestId('item-a')).getByTestId('item-approve'))
    await waitFor(() => expect(screen.queryByTestId('item-a')).not.toBeInTheDocument())
    expect(screen.getByTestId('tab-count-pending')).toHaveTextContent('1')
    expect(screen.getByTestId('tab-count-claude_md')).toHaveTextContent('1')
    expect(m.approveKnowledge).toHaveBeenCalledWith('widgets', 'a')
    resolve(item({ id: 'a', status: 'approved' }))
  })

  it('rolls back and toasts when approving fails', async () => {
    const { toast } = await import('sonner')
    m.approveKnowledge.mockRejectedValue(new HttpError(500, 'disk full'))
    renderPage()
    await userEvent.click(within(await screen.findByTestId('item-a')).getByTestId('item-approve'))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Could not approve', { description: 'disk full' }))
    expect(await screen.findByTestId('item-a')).toBeInTheDocument()
  })

  it('reject removes the item to History', async () => {
    statefulServer([A, B])
    await userEvent.click(within(await screen.findByTestId('item-a')).getByTestId('item-reject'))
    expect(m.rejectKnowledge).toHaveBeenCalledWith('widgets', 'a')
    await waitFor(() => expect(screen.queryByTestId('item-a')).not.toBeInTheDocument())
  })

  it('a 409 refreshes instead of showing an error', async () => {
    const { toast } = await import('sonner')
    m.approveKnowledge.mockRejectedValue(new HttpError(409, 'wrong_status'))
    renderPage()
    await userEvent.click(within(await screen.findByTestId('item-a')).getByTestId('item-approve'))
    await waitFor(() => expect(toast.info).toHaveBeenCalled())
    expect(toast.error).not.toHaveBeenCalled()
  })

  it('failed memory items show the error and offer Retry in Pending', async () => {
    renderPage([item({ id: 'f', status: 'failed', destination: 'memory', error: 'cannot write ~/memory' })])
    const card = await screen.findByTestId('item-f')
    expect(within(card).getByTestId('item-error')).toHaveTextContent('cannot write')
    expect(within(card).getByTestId('item-approve')).toHaveTextContent('Retry')
  })

  it('For CLAUDE.md lists approved notes and opens one PR', async () => {
    m.openClaudeMdPr.mockResolvedValue({ pr: { number: 12, url: 'https://x/pull/12' }, items: ['c'] })
    renderPage([item({ id: 'c', status: 'approved' })], { claude_md_pr: { number: 11, url: 'https://x/pull/11' } })
    await userEvent.click(await screen.findByTestId('tab-claude_md'))
    expect(await screen.findByTestId('item-c')).toBeInTheDocument()
    expect(screen.getByTestId('pr-bar')).toHaveTextContent('1 approved note ready')
    expect(screen.getByTestId('open-pr-link')).toHaveAttribute('href', 'https://x/pull/11')
    // approved items can be edited but not decided again
    expect(within(screen.getByTestId('item-c')).queryByTestId('item-approve')).not.toBeInTheDocument()
    await userEvent.click(screen.getByTestId('open-pr'))
    await waitFor(() => expect(m.openClaudeMdPr).toHaveBeenCalledWith('widgets'))
  })

  it('Open PR is disabled with nothing approved, and the tab is empty', async () => {
    renderPage()
    await userEvent.click(await screen.findByTestId('tab-claude_md'))
    expect(await screen.findByTestId('empty-claude_md')).toBeInTheDocument()
    expect(screen.getByTestId('open-pr')).toBeDisabled()
  })

  it('History shows applied notes with their PR and rejected ones', async () => {
    renderPage([
      item({ id: 'h1', status: 'applied', pr: { number: 9, url: 'https://x/pull/9' }, decided_at: '2026-11-21T10:00:00Z' }),
      item({ id: 'h2', status: 'rejected', title: 'Nope' }),
    ])
    await userEvent.click(await screen.findByTestId('tab-history'))
    const applied = await screen.findByTestId('item-h1')
    expect(within(applied).getByTestId('item-status')).toHaveTextContent('Applied')
    expect(within(applied).getByRole('link', { name: /PR #9/ })).toHaveAttribute('href', 'https://x/pull/9')
    expect(within(screen.getByTestId('item-h2')).getByTestId('item-status')).toHaveTextContent('Rejected')
    expect(within(applied).queryByTestId('item-approve')).not.toBeInTheDocument()
  })

  it('has an empty Pending state', async () => {
    renderPage([])
    expect(await screen.findByTestId('empty-pending')).toBeInTheDocument()
  })

  it('shows an error with retry when the inbox fails', async () => {
    m.getKnowledge.mockRejectedValueOnce(new Error('boom')).mockResolvedValue(view([A]))
    renderApp(<KnowledgePage />, { path: '/r/widgets/knowledge', route: '/r/:repo/knowledge' })
    const err = await screen.findByTestId('knowledge-error')
    expect(err).toHaveTextContent('boom')
    await userEvent.click(within(err).getByRole('button', { name: /Retry/ }))
    expect(await screen.findByTestId('item-a')).toBeInTheDocument()
  })
})

describe('keyboard', () => {
  it('j/k move the selection, a approves, x rejects, e edits', async () => {
    m.approveKnowledge.mockResolvedValue({})
    m.rejectKnowledge.mockResolvedValue({})
    renderPage()
    await screen.findByTestId('item-a')
    expect(screen.getByTestId('item-a')).toHaveAttribute('data-selected')
    await userEvent.keyboard('j')
    expect(screen.getByTestId('item-b')).toHaveAttribute('data-selected')
    await userEvent.keyboard('k')
    expect(screen.getByTestId('item-a')).toHaveAttribute('data-selected')
    await userEvent.keyboard('e')
    expect(within(screen.getByTestId('item-a')).getByTestId('item-edit')).toBeInTheDocument()
    await userEvent.keyboard('{Escape}')
    await userEvent.keyboard('a')
    expect(m.approveKnowledge).toHaveBeenCalledWith('widgets', 'a')
    // the selection moved to the neighbour
    await waitFor(() => expect(screen.getByTestId('item-b')).toHaveAttribute('data-selected'))
    await userEvent.keyboard('x')
    expect(m.rejectKnowledge).toHaveBeenCalledWith('widgets', 'b')
  })

  it('does not fire while typing in a field', async () => {
    renderPage()
    const card = await screen.findByTestId('item-a')
    await userEvent.click(within(card).getByTestId('item-edit-btn'))
    await userEvent.type(within(card).getByTestId('edit-body'), 'ajxek')
    expect(m.approveKnowledge).not.toHaveBeenCalled()
    expect(m.rejectKnowledge).not.toHaveBeenCalled()
    expect(within(card).getByTestId('edit-body')).toHaveValue(`${A.body_md}ajxek`)
  })

  it('ignores shortcuts with a modifier', async () => {
    renderPage()
    await screen.findByTestId('item-a')
    await userEvent.keyboard('{Control>}a{/Control}')
    expect(m.approveKnowledge).not.toHaveBeenCalled()
  })
})
