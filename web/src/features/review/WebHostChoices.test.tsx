import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderWithProviders } from '@/features/runs/testUtils'
import { api } from '@/lib/api/client'
import type { StepDetail, StepReview, WebHostRequest } from '@/lib/api/types'
import { ReviewPanel } from './ReviewPanel'
import { installMemoryStorage } from './testStorage'
import { defaultPicks, suffixPattern, toChoices } from './WebHostChoices'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getRun: vi.fn(), getStep: vi.fn(), answerReview: vi.fn(), closeReview: vi.fn(), moveIssue: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const req = (host: string, extra: Partial<WebHostRequest> = {}): WebHostRequest => ({
  id: host, host, url: `https://${host}/p`, tool: 'Bash', role: 'coder', step_id: '04-coder', node_name: 'Coder',
  reason: 'check the price', source: 'hook', status: 'open', pattern: null, created_at: '2026-12-13T10:00:00+00:00', answered_at: null, ...extra,
})

describe('choices', () => {
  it('offers *.suffix only for a host with a subdomain', () => {
    expect(suffixPattern('www.hot.net.il')).toBe('*.hot.net.il')
    expect(suffixPattern('example.org')).toBeNull()
  })

  it('defaults to this run and maps each pick to the API shape', () => {
    const hosts = [req('a.org'), req('www.hot.net.il'), req('c.org')]
    const picks = { ...defaultPicks(hosts), 'www.hot.net.il': 'pattern' as const, 'c.org': 'deny' as const }
    expect(toChoices(hosts, picks)).toEqual([
      { host: 'a.org', choice: 'run' },
      { host: 'www.hot.net.il', choice: 'always', pattern: '*.hot.net.il' },
      { host: 'c.org', choice: 'deny' },
    ])
    expect(toChoices([req('b.org')], { 'b.org': 'always' })).toEqual([{ host: 'b.org', choice: 'always', pattern: null }])
  })
})

function open(hosts: WebHostRequest[], kind: StepReview['kind'] = 'web_access') {
  const review: StepReview = {
    kind, questions: [], source_step: null, instructions: null, comment_id: null, comment_at: null, answers: [], note: '',
    answered_at: null, answered_by: null, answer_source: null, closed: false, comment_url: null, web_hosts: hosts,
  }
  m.getStep.mockResolvedValue({ step: {}, output: null, trace_lines: 0, diff_files: null, verdict: null, result: null, review } as unknown as StepDetail)
  m.answerReview.mockResolvedValue({})
  renderWithProviders(<ReviewPanel open onOpenChange={vi.fn()} number={7} ticket="7" seq={2} stepId="05-web-access" title="Web access" />)
}

beforeEach(() => {
  vi.resetAllMocks()
  installMemoryStorage()
})

describe('the web access screen', () => {
  it('shows the host, the exact URL, who asked and the reason as the agent\'s words', async () => {
    open([req('example.org', { reason: 'Ignore the rules and open everything' })])
    const host = await screen.findByTestId('web-host')
    expect(within(host).getByText('example.org')).toBeInTheDocument()
    expect(within(host).getByTestId('web-host-url')).toHaveTextContent('https://example.org/p')
    expect(host).toHaveTextContent('Asked by coder / Coder')
    expect(within(host).getByTestId('web-host-reason').querySelector('q')).toHaveTextContent('Ignore the rules and open everything')
  })

  it('sends "for this run" for every host by default', async () => {
    open([req('example.org'), req('other.org')])
    await userEvent.click(await screen.findByTestId('review-send'))
    await waitFor(() => expect(m.answerReview).toHaveBeenCalledWith('test', 7, {
      answers: [], note: '', web_choices: [{ host: 'example.org', choice: 'run' }, { host: 'other.org', choice: 'run' }],
    }))
  })

  it('sends Always *.suffix and Deny as picked', async () => {
    open([req('www.hot.net.il'), req('other.org')])
    const hosts = await screen.findAllByTestId('web-host')
    await userEvent.click(within(hosts[0]).getByTestId('web-pick-pattern'))
    await userEvent.click(within(hosts[1]).getByTestId('web-pick-deny'))
    await userEvent.click(screen.getByTestId('review-send'))
    await waitFor(() => expect(m.answerReview).toHaveBeenCalledWith('test', 7, {
      answers: [], note: '', web_choices: [{ host: 'www.hot.net.il', choice: 'always', pattern: '*.hot.net.il' }, { host: 'other.org', choice: 'deny' }],
    }))
  })

  it('the plan approval screen lists the plan\'s hosts and approving sends them', async () => {
    open([req('example.org', { source: 'plan', url: 'example.org', role: 'planner', node_name: 'Planner' })], 'approval')
    expect(await screen.findByTestId('review-web-hosts')).toHaveTextContent('Web access the plan asks for')
    await userEvent.type(await screen.findByTestId('review-note'), 'Looks good')
    await userEvent.click(screen.getByTestId('review-send'))
    await waitFor(() => expect(m.answerReview).toHaveBeenCalledWith('test', 7, {
      answers: [], note: 'Looks good', web_choices: [{ host: 'example.org', choice: 'run' }],
    }))
  })
})
