import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { HttpError, api } from '@/lib/api/client'
import type { FollowUp, FollowUpsChatResponse } from '@/lib/api/types'
import { commonBoard } from './FollowUpsChat'
import FollowUpsPage from './FollowUpsPage'
import { featuresOn } from '@/test/features'
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      listRepos: vi.fn(), getFeatures: vi.fn(), listWorkflows: vi.fn(), listFollowUps: vi.fn(), closeFollowUp: vi.fn(),
      closeFollowUps: vi.fn(), ticketFromFollowUp: vi.fn(), activeSkills: vi.fn(), followUpsChat: vi.fn(), createIssue: vi.fn(),
      linkFollowUps: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const row = (id: number, over: Partial<FollowUp> = {}): FollowUp => ({
  id, summary: `Summary ${id}`, detail: '', reviewer: 'Code review', run_ticket: '7', run_seq: 2, step_id: '05-code-review',
  status: 'pending', ticket_number: null, ticket_url: null, created_at: '2026-01-02T03:04:05Z',
  impact: 'high', effort: 'S', category: null, file: null, line: null, pr_number: null, workflow_id: null, ranked_by: null, group_ticket: null,
  ...over,
})
const board = (id: string, name: string) => ({ meta: { id, name, description: '', type: 'dev', created_at: '', active_version: 1 }, counts: {} })
const TOP5 = {
  skill: { id: 'top-5-follow-ups', name: 'top-5-follow-ups', label: 'Top 5 worth doing', icon: 'list-checks', builtin: true },
  rule: { scope: 'global', repo: null, chat_type: 'followups', state: 'on' },
}
const pick = (ids: number[], title = 'Rename the helper') => ({
  title, why: 'Small change, high impact.', impact: 'high', effort: 'S', files: ['src/a.py'], source_ids: ids,
  draft: { title: `Ticket: ${title}`, body: `Do it.\n\n## Source follow-ups\n- Follow-up #${ids[0]}` },
})
const answer = (over: Partial<FollowUpsChatResponse> = {}): FollowUpsChatResponse => ({ reply: 'Here are my picks.', picks: [], already_fixed: [], ...over })

const mobile = () => {
  window.matchMedia = ((q: string) => ({ matches: true, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} })) as unknown as typeof window.matchMedia
}
const startTop5 = async (panel: HTMLElement) => {
  const bar = await within(panel).findByTestId('skill-top-5-follow-ups')
  await userEvent.click(within(bar).getByRole('button', { name: 'Top 5 worth doing' }))
}
const renderPage = () => renderApp(<FollowUpsPage />, { path: '/r/widgets/follow-ups', route: '/r/:repo/follow-ups' })

describe('Follow-ups chat', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    stubMatchMedia()
    m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
    m.getFeatures.mockResolvedValue(featuresOn('mifal-156-followups-grouped', 'mifal-157-followups-chat'))
    m.listWorkflows.mockResolvedValue([board('default', 'Default'), board('alpha', 'Alpha')])
    m.listFollowUps.mockResolvedValue([row(1, { workflow_id: 'alpha' }), row(2, { workflow_id: 'alpha' }), row(3, { workflow_id: 'default' })])
    m.activeSkills.mockResolvedValue([TOP5])
    m.createIssue.mockResolvedValue({ number: 42, url: 'https://github.com/o/r/issues/42', started: true, workflow: 'alpha' })
    m.linkFollowUps.mockResolvedValue([])
    m.closeFollowUps.mockResolvedValue([])
  })

  it('is hidden while the toggle is off', async () => {
    m.getFeatures.mockResolvedValue(featuresOn('mifal-156-followups-grouped'))
    renderPage()
    await screen.findAllByTestId('follow-up-group')
    expect(screen.queryByTestId('followups-chat')).toBeNull()
    expect(screen.queryByTestId('followups-chat-open')).toBeNull()
  })

  it('docks a panel with the skill bar and sends a free question', async () => {
    m.followUpsChat.mockResolvedValue(answer({ reply: 'They are about input checks.' }))
    renderPage()
    const panel = await screen.findByTestId('followups-chat-panel')
    expect(await within(panel).findByTestId('skill-top-5-follow-ups')).toBeInTheDocument()
    await userEvent.type(within(panel).getByTestId('chat-input'), 'what are the security ones about?')
    await userEvent.click(within(panel).getByTestId('chat-send'))
    expect(await within(panel).findByText('They are about input checks.')).toBeInTheDocument()
    expect(m.followUpsChat).toHaveBeenCalledWith('widgets', { messages: [{ role: 'user', content: 'what are the security ones about?' }] })
  })

  it('starts the skill, shows the banner and renders the picks as cards', async () => {
    m.followUpsChat.mockResolvedValueOnce(answer({ picks: [pick([1, 2]), pick([3], 'Add a test')], already_fixed: [{ id: 9, summary: 'Old thing', reason: 'rewritten' }] }))
    renderPage()
    const panel = await screen.findByTestId('followups-chat-panel')
    await startTop5(panel)
    expect(await within(panel).findAllByTestId('pick-card')).toHaveLength(2)
    expect(m.followUpsChat.mock.calls[0][1].skill).toEqual({ id: 'top-5-follow-ups' })
    expect(within(panel).getByText('Rename the helper')).toBeInTheDocument()
    expect(within(panel).getAllByTestId('pick-impact')[0]).toHaveTextContent('Impact high')
    expect(within(panel).getAllByTestId('pick-sources')[0]).toHaveTextContent('#1 #2')
    expect(within(panel).getByTestId('fixed-list')).toHaveTextContent('Old thing')
    // the next turn keeps the skill loaded
    m.followUpsChat.mockResolvedValueOnce(answer({ reply: 'More.' }))
    await userEvent.type(within(panel).getByTestId('chat-input'), 'why the first?')
    await userEvent.click(within(panel).getByTestId('chat-send'))
    await within(panel).findByText('More.')
    expect(m.followUpsChat.mock.calls[1][1].skill).toEqual({ id: 'top-5-follow-ups', resume: true })
  })

  it('Create makes the issue on the most common source board in Ready, then links every source', async () => {
    m.followUpsChat.mockResolvedValue(answer({ picks: [pick([1, 2])] }))
    renderPage()
    const panel = await screen.findByTestId('followups-chat-panel')
    await startTop5(panel)
    await userEvent.click(await within(panel).findByTestId('pick-create'))
    await waitFor(() => expect(within(panel).getByTestId('pick-done')).toHaveTextContent('Created #42'))
    expect(m.createIssue).toHaveBeenCalledWith('widgets', {
      title: 'Ticket: Rename the helper', body: expect.stringContaining('Follow-up #1'), workflow: 'alpha', start: true,
    })
    expect(m.linkFollowUps).toHaveBeenCalledWith('widgets', { ids: [1, 2], issue_number: 42, issue_url: 'https://github.com/o/r/issues/42' })
    expect(m.createIssue).toHaveBeenCalledTimes(1)
  })

  it('a failed link is retried without creating a second issue', async () => {
    m.followUpsChat.mockResolvedValue(answer({ picks: [pick([1])] }))
    m.linkFollowUps.mockRejectedValueOnce(new Error('boom'))
    renderPage()
    const panel = await screen.findByTestId('followups-chat-panel')
    await startTop5(panel)
    await userEvent.click(await within(panel).findByTestId('pick-create'))
    expect(await within(panel).findByTestId('pick-error')).toHaveTextContent('Created #42, but linking the follow-ups failed: boom')
    await userEvent.click(within(panel).getByTestId('pick-create'))
    await waitFor(() => expect(within(panel).getByTestId('pick-done')).toBeInTheDocument())
    expect(m.createIssue).toHaveBeenCalledTimes(1)
    expect(m.linkFollowUps).toHaveBeenCalledTimes(2)
  })

  it('a failed create shows the error and can be tried again', async () => {
    m.followUpsChat.mockResolvedValue(answer({ picks: [pick([1])] }))
    m.createIssue.mockRejectedValueOnce(new Error('no board'))
    renderPage()
    const panel = await screen.findByTestId('followups-chat-panel')
    await startTop5(panel)
    await userEvent.click(await within(panel).findByTestId('pick-create'))
    expect(await within(panel).findByTestId('pick-error')).toHaveTextContent('Could not create the ticket: no board')
    expect(m.linkFollowUps).not.toHaveBeenCalled()
    await userEvent.click(within(panel).getByTestId('pick-create'))
    await waitFor(() => expect(within(panel).getByTestId('pick-done')).toBeInTheDocument())
  })

  it('Preview shows the drafted ticket', async () => {
    m.followUpsChat.mockResolvedValue(answer({ picks: [pick([1])] }))
    renderPage()
    const panel = await screen.findByTestId('followups-chat-panel')
    await startTop5(panel)
    await userEvent.click(await within(panel).findByTestId('pick-preview'))
    const dialog = await screen.findByTestId('pick-preview-dialog')
    expect(dialog).toHaveTextContent('Ticket: Rename the helper')
    expect(within(dialog).getByTestId('pick-preview-body')).toHaveTextContent('Follow-up #1')
    expect(m.createIssue).not.toHaveBeenCalled()
  })

  it('a pick whose sources were taken meanwhile cannot be created', async () => {
    m.followUpsChat.mockResolvedValue(answer({ picks: [pick([1, 99])] }))
    renderPage()
    const panel = await screen.findByTestId('followups-chat-panel')
    await startTop5(panel)
    expect(await within(panel).findByTestId('pick-gone')).toHaveTextContent('#99 is no longer open')
    expect(within(panel).getByTestId('pick-create')).toBeDisabled()
  })

  it('Close these N closes the already-fixed ones', async () => {
    m.followUpsChat.mockResolvedValue(answer({ already_fixed: [{ id: 1, summary: 'a', reason: 'x' }, { id: 2, summary: 'b', reason: 'y' }] }))
    renderPage()
    const panel = await screen.findByTestId('followups-chat-panel')
    await startTop5(panel)
    await userEvent.click(await within(panel).findByRole('button', { name: 'Close these 2' }))
    expect(m.closeFollowUps).not.toHaveBeenCalled()
    await userEvent.click(await screen.findByTestId('confirm-close'))
    await waitFor(() => expect(within(panel).getByTestId('fixed-done')).toBeInTheDocument())
    expect(m.closeFollowUps).toHaveBeenCalledWith('widgets', [1, 2])
  })

  it('ends the skill with a note when the server refuses it', async () => {
    const err = new HttpError(409, 'not active', { reason: 'skill_refused' })
    m.followUpsChat.mockRejectedValue(err)
    renderPage()
    const panel = await screen.findByTestId('followups-chat-panel')
    await startTop5(panel)
    expect(await within(panel).findByText(/skill is no longer available/)).toBeInTheDocument()
  })

  it('on mobile it is a sheet opened from the header button', async () => {
    mobile()
    m.followUpsChat.mockResolvedValue(answer({ reply: 'Hi.' }))
    renderPage()
    expect(screen.queryByTestId('followups-chat-panel')).toBeNull()
    await userEvent.click(await screen.findByTestId('followups-chat-open'))
    const sheet = await screen.findByTestId('followups-chat-panel')
    expect(within(sheet).getByTestId('chat-input')).toBeInTheDocument()
    await userEvent.type(within(sheet).getByTestId('chat-input'), 'hello')
    await userEvent.click(within(sheet).getByTestId('chat-send'))
    expect(await within(sheet).findByText('Hi.')).toBeInTheDocument()
  })
})

describe('commonBoard', () => {
  it('is the workflow most of the picks sources came from', () => {
    const wf = new Map<number, string | null>([[1, 'a'], [2, 'b'], [3, 'b'], [4, null]])
    expect(commonBoard([pick([1]), pick([2, 3, 4])], wf)).toBe('b')
    expect(commonBoard([pick([4])], wf)).toBeNull()
  })
})
