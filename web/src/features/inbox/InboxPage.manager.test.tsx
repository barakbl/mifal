import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { makeAttention, makeItem } from './fixtures'
import InboxPage from './InboxPage'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getAttention: vi.fn(), applyManagerOption: vi.fn(), dismissManagerProblem: vi.fn(), listRepos: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue(makeList([makeRepo()]))
})

const suggestion = () =>
  makeItem({
    id: 'mg', kind: 'manager', action: 'manager_apply', issue_number: 7, title: 'Broken build', problem_key: 'k1',
    summary: 'The tests timed out; it looks transient.',
    options: [
      { index: 0, label: 'Resume the run', why: 'Continues at the failed step.', action: 'resume', recommended: true },
      { index: 1, label: 'Send back to the Coder', why: 'Asks the Coder to look.', action: 'send_back', recommended: false },
    ],
  })
const open = () => renderApp(<InboxPage />, { path: '/inbox', route: '/inbox' })

describe('InboxPage manager suggestions', () => {
  it('shows the analysis, one button per option with the recommended one marked, and Dismiss', async () => {
    m.getAttention.mockResolvedValue(makeAttention([suggestion()]))
    open()
    const row = within(await screen.findByTestId('inbox-row'))
    expect(row.getByTestId('inbox-summary')).toHaveTextContent('The tests timed out; it looks transient.')
    expect(row.getByTestId('inbox-kind')).toHaveTextContent('Manager suggests')
    const options = row.getAllByTestId('manager-option')
    expect(options.map((o) => o.textContent)).toEqual(['Resume the run', 'Send back to the Coder'])
    expect(options[0]).toHaveAttribute('data-recommended', 'true')
    expect(options[1]).not.toHaveAttribute('data-recommended')
    expect(options[0]).toHaveAttribute('title', 'Continues at the failed step.')
    expect(row.getAllByTestId('manager-why')[0]).toHaveTextContent('Recommended. Continues at the failed step.')
    expect(row.getByTestId('manager-dismiss')).toHaveTextContent('Dismiss')
    for (const b of [...options, row.getByTestId('manager-dismiss')]) expect(b.className).toContain('max-md:min-h-10')
  })

  it('an option calls the server with its index and shows the result', async () => {
    m.getAttention.mockResolvedValue(makeAttention([suggestion()]))
    m.applyManagerOption.mockResolvedValue({ ok: true, message: 'Resumed #7: run 2 is queued.' })
    open()
    await userEvent.click(await screen.findByRole('button', { name: 'Send back to the Coder' }))
    expect(m.applyManagerOption).toHaveBeenCalledWith('widgets', 'k1', 1)
    expect(await screen.findByTestId('inbox-result')).toHaveTextContent('Resumed #7: run 2 is queued.')
    expect(screen.queryByTestId('manager-option')).toBeNull()
  })

  it('Dismiss ignores the problem', async () => {
    m.getAttention.mockResolvedValue(makeAttention([suggestion()]))
    m.dismissManagerProblem.mockResolvedValue({ ok: true, message: 'Dismissed' })
    open()
    await userEvent.click(await screen.findByRole('button', { name: 'Dismiss' }))
    expect(m.dismissManagerProblem).toHaveBeenCalledWith('widgets', 'k1')
    expect(await screen.findByTestId('inbox-result')).toHaveTextContent('Dismissed')
  })

  it('a refused option shows the server message and keeps the buttons', async () => {
    m.getAttention.mockResolvedValue(makeAttention([suggestion()]))
    m.applyManagerOption.mockRejectedValue(new Error('The run is active'))
    open()
    await userEvent.click(await screen.findByRole('button', { name: 'Resume the run' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('The run is active')
    await waitFor(() => expect(screen.getByRole('button', { name: 'Resume the run' })).toBeEnabled())
    expect(screen.getAllByTestId('manager-option')).toHaveLength(2)
  })

  it('an answer option offers "Write my own": the review page with the draft', async () => {
    m.getAttention.mockResolvedValue(makeAttention([makeItem({
      id: 'mq', kind: 'manager', action: 'manager_apply', issue_number: 7, title: 'Add search', problem_key: 'k2', link: '/r/widgets/runs/7/1',
      summary: 'The plan asks which database.',
      options: [
        { index: 0, label: 'Answer: Use Postgres', why: 'In the stack.', action: 'answer', recommended: true, draft: 'Use Postgres' },
        { index: 1, label: 'Answer: Use SQLite', why: 'Simpler.', action: 'answer', recommended: false, draft: 'Use SQLite' },
      ],
    })]))
    open()
    const own = await screen.findByTestId('manager-write-own')
    expect(own).toHaveTextContent('Write my own')
    expect(own).toHaveAttribute('href', '/r/widgets/runs/7/1?draft=Use%20Postgres')
  })

  it('no "Write my own" when no option answers a question', async () => {
    m.getAttention.mockResolvedValue(makeAttention([suggestion()]))
    open()
    await screen.findByTestId('manager-options')
    expect(screen.queryByTestId('manager-write-own')).toBeNull()
  })
})
