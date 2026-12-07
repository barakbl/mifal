import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { BriefState, DesignOptionState, DesignVersion, OptionsPlan, StudioJob, StudioState } from '@/lib/api/types'
import DesignStudioPage from './DesignStudioPage'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getDesign: vi.fn(), getBrief: vi.fn(), saveBrief: vi.fn(), approveBrief: vi.fn(), raiseDesignBudget: vi.fn(), closeReview: vi.fn(),
      getDesignOption: vi.fn(), buildDesignOption: vi.fn(), applyDesignChanges: vi.fn(), restoreDesignVersion: vi.fn(),
      listPins: vi.fn(), addPin: vi.fn(), patchPin: vi.fn(), getDesignChat: vi.fn(), sendDesignChat: vi.fn(), listRepos: vi.fn(),
      getOptionsPlan: vi.fn(), proposeDirections: vi.fn(), startOptions: vi.fn(), rebuildOptions: vi.fn(), pickOption: vi.fn(),
    },
  }
})
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))
vi.mock('@/components/site-header', () => ({ SiteHeader: () => <header /> }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const job = (over: Partial<StudioJob> = {}): StudioJob => ({
  id: 'j1', kind: 'build', status: 'running', model: null, started_at: '', ended_at: null, duration_ms: null, cost_usd: 0, cap_usd: 3.33,
  num_turns: null, prompt_file: null, output_file: null, error: null, option: 'a', version: 'v1', ...over,
})
const v1: DesignVersion = { id: 'v1', kind: 'build', from_version: null, job: 'j1', cost_usd: 1, summary: '', warnings: [], created_at: '' }
const brief: BriefState = { markdown: '# T\n', has_ui: true, approved: true, comment_url: null, demos_exist: true }
const planned = (id: string, round = 1) => ({ id, name: id === 'a' ? 'Dense table' : id === 'b' ? 'Cards' : `Round ${round}`, direction: `dir ${id}`, round })
const plan = (over: Partial<OptionsPlan> = {}): OptionsPlan => ({
  rounds: [{ n: 1, brief_sha: 'x', options: [planned('a'), planned('b')] }], current: 1, picked: null, brief_changed: false, build_cap_usd: 5, ...over,
})
const studio = (ids: string[], over: Partial<StudioState> = {}): StudioState => ({
  ticket: '9', seq: 1, status: 'waiting', stage: 'Design studio', budget_usd: 10, spent_usd: 1, remaining_usd: 9, paused: false,
  jobs: [], options: ids.map((id) => ({ id, versions: ['v1'] })), ...over,
})

function renderPage() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>
      <MemoryRouter initialEntries={['/r/test/design/9']}>
        <Routes><Route path="/r/:repo/design/:issue" element={<DesignStudioPage />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  m.getBrief.mockResolvedValue(brief)
  m.listPins.mockResolvedValue([])
  m.getDesignChat.mockResolvedValue({ messages: [], paused: false })
  m.getDesignOption.mockImplementation(async (_r: string, _n: number, id: string): Promise<DesignOptionState> => ({
    id, versions: [v1], building: null, failed: null, brief_changed: false, pending_messages: 0,
  }))
})

const fill = async (i: number, name: string, direction: string) => {
  await userEvent.type(screen.getByLabelText(`Option ${i} name`), name)
  await userEvent.type(screen.getByLabelText(`Option ${i} direction`), direction)
}

describe('the options setup', () => {
  beforeEach(() => {
    m.getDesign.mockResolvedValue(studio([]))
    m.getOptionsPlan.mockResolvedValue(plan({ rounds: [], current: 0 }))
    m.startOptions.mockResolvedValue([job()])
  })

  it('defaults to 2 options, and 1 and 3 change the cards and the budget line', async () => {
    renderPage()
    expect(await screen.findByTestId('count-2')).toHaveAttribute('aria-checked', 'true')
    expect(screen.getAllByTestId(/^direction-\d$/)).toHaveLength(2)
    expect(screen.getByTestId('options-budget')).toHaveTextContent('Up to $4.50 each, $9.00 held back of $9.00 left')
    await userEvent.click(screen.getByTestId('count-3'))
    expect(screen.getAllByTestId(/^direction-\d$/)).toHaveLength(3)
    expect(screen.getByTestId('options-budget')).toHaveTextContent('Up to $3.00 each, $9.00 held back')
    await userEvent.click(screen.getByTestId('count-1'))
    expect(screen.getAllByTestId(/^direction-\d$/)).toHaveLength(1)
    expect(screen.getByTestId('options-budget')).toHaveTextContent('Up to $5.00 each')
  })

  it('sends the edited directions, and needs distinct ones', async () => {
    renderPage()
    await screen.findByTestId('count-2')
    await fill(1, 'Table', 'One table')
    await fill(2, 'Table', 'Cards')
    expect(screen.getByTestId('build-options')).toBeDisabled() // the same name twice
    await userEvent.clear(screen.getByLabelText('Option 2 name'))
    await userEvent.type(screen.getByLabelText('Option 2 name'), 'Cards')
    await userEvent.click(screen.getByTestId('build-options'))
    await waitFor(() => expect(m.startOptions).toHaveBeenCalledWith('test', 9, [
      { name: 'Table', direction: 'One table' }, { name: 'Cards', direction: 'Cards' },
    ]))
  })

  it('one option needs only a name', async () => {
    renderPage()
    await userEvent.click(await screen.findByTestId('count-1'))
    await userEvent.type(screen.getByLabelText('Option 1 name'), 'Solo')
    await userEvent.click(screen.getByTestId('build-options'))
    await waitFor(() => expect(m.startOptions).toHaveBeenCalledWith('test', 9, [{ name: 'Solo', direction: '' }]))
  })

  it('refuses a budget that is too low for the options', async () => {
    m.getDesign.mockResolvedValue(studio([], { remaining_usd: 2.5, spent_usd: 7.5 }))
    renderPage()
    await userEvent.click(await screen.findByTestId('count-3'))
    await fill(1, 'A', 'x')
    await fill(2, 'B', 'y')
    await fill(3, 'C', 'z')
    expect(screen.getByTestId('options-budget')).toHaveTextContent('too little for 3 options')
    expect(screen.getByTestId('build-options')).toBeDisabled()
    await userEvent.click(screen.getByTestId('count-2')) // $1.25 each is enough
    expect(screen.getByTestId('build-options')).toBeEnabled()
  })
})

describe('several options', () => {
  beforeEach(() => {
    m.getDesign.mockResolvedValue(studio(['a', 'b']))
    m.getOptionsPlan.mockResolvedValue(plan())
  })

  it('switches between the options with tabs, and a change needs the pick', async () => {
    renderPage()
    await waitFor(() => expect(screen.getByTestId('option-title')).toHaveTextContent('A · Dense table'))
    expect(screen.getByTestId('option-direction')).toHaveTextContent('dir a')
    expect(screen.getByTestId('apply-hint')).toHaveTextContent('Pick this option to change it')
    expect(screen.getByTestId('apply-changes')).toBeDisabled()
    expect(screen.queryByTestId('pin-mode')).not.toBeInTheDocument()
    expect(screen.getByTestId('chat-blocked')).toHaveTextContent('Pick this option to chat and pin')
    await userEvent.click(screen.getByTestId('tab-b'))
    await waitFor(() => expect(screen.getByTestId('option-title')).toHaveTextContent('B · Cards'))
  })

  it('Pick this option picks it, and then it can be changed', async () => {
    m.pickOption.mockResolvedValue(plan({ picked: 'b' }))
    renderPage()
    await userEvent.click(await screen.findByTestId('tab-b'))
    m.getOptionsPlan.mockResolvedValue(plan({ picked: 'b' }))
    await userEvent.click(await screen.findByTestId('pick-b'))
    await waitFor(() => expect(m.pickOption).toHaveBeenCalledWith('test', 9, 'b'))
    expect(await screen.findByTestId('picked-badge')).toBeInTheDocument()
    expect(screen.getByTestId('pin-mode')).toBeInTheDocument()
  })

  it('the picked option shows its badge and the pin tools', async () => {
    m.getOptionsPlan.mockResolvedValue(plan({ picked: 'a' }))
    renderPage()
    expect(await screen.findByTestId('picked-badge')).toBeInTheDocument()
    expect(screen.getByTestId('pin-mode')).toBeInTheDocument()
    expect(screen.queryByTestId('pick-a')).not.toBeInTheDocument()
  })

  it('side by side shows one frame per built option; Pick there picks and goes back to the tabs', async () => {
    m.pickOption.mockResolvedValue(plan({ picked: 'a' }))
    renderPage()
    await userEvent.click(await screen.findByTestId('side-toggle'))
    const side = await screen.findByTestId('side-by-side')
    expect(within(side).getAllByTestId('demo-frame')).toHaveLength(2)
    expect(within(side).getByTestId('side-a')).toHaveTextContent('dir a')
    await userEvent.click(within(side).getByTestId('side-pick-a'))
    await waitFor(() => expect(m.pickOption).toHaveBeenCalledWith('test', 9, 'a'))
    await waitFor(() => expect(screen.queryByTestId('side-by-side')).not.toBeInTheDocument())
  })

  it('a message and a pin can bring an idea over from the other option', async () => {
    m.getOptionsPlan.mockResolvedValue(plan({ picked: 'a' }))
    const sent = { messages: [{ id: 'm1', role: 'user', text: 'use its filter bar', at: '', applied_in: null, bring_from: { option: 'b', version: 'v1' } }], paused: false }
    m.sendDesignChat.mockImplementation(async () => { m.getDesignChat.mockResolvedValue(sent); return sent })
    renderPage()
    const select = await screen.findByTestId('bring-select')
    expect(within(select).getAllByRole('option').map((o) => o.textContent)).toEqual(['None', 'Option B'])
    await userEvent.selectOptions(select, 'b')
    await userEvent.type(screen.getByTestId('chat-input'), 'use its filter bar')
    await userEvent.click(screen.getByTestId('chat-send'))
    await waitFor(() => expect(m.sendDesignChat).toHaveBeenCalledWith('test', 9, 'a', 'v1', 'use its filter bar', { option: 'b' }))
    expect(await screen.findByTestId('chat-bring-m1')).toHaveTextContent('from Option B')
  })

  it('no bring-over select when there is no other built option', async () => {
    m.getDesign.mockResolvedValue(studio(['a']))
    m.getOptionsPlan.mockResolvedValue(plan({ picked: 'a' }))
    renderPage()
    await screen.findByTestId('chat-input')
    expect(screen.queryByTestId('bring-select')).not.toBeInTheDocument()
  })

  it('a building option shows the job; a failed one retries', async () => {
    m.getDesign.mockResolvedValue(studio(['a'], { jobs: [job({ option: 'b' })] }))
    renderPage()
    await userEvent.click(await screen.findByTestId('tab-b'))
    expect(await screen.findByTestId('design-working')).toHaveTextContent('Building B · Cards')
  })
})

describe('rebuilding the options', () => {
  const round2 = (over: Partial<OptionsPlan> = {}) => plan({
    rounds: [
      { n: 1, brief_sha: 'x', options: [planned('a'), planned('b')] },
      { n: 2, brief_sha: 'y', options: [planned('c', 2), planned('d', 2)] },
    ],
    current: 2, ...over,
  })

  it('opens a dialog, sends the directions to rebuildOptions and keeps the history', async () => {
    m.getDesign.mockResolvedValue(studio(['a', 'b']))
    m.getOptionsPlan.mockResolvedValue(plan({ brief_changed: true }))
    m.rebuildOptions.mockResolvedValue([job({ option: 'c' }), job({ id: 'j2', option: 'd' })])
    renderPage()
    expect(await screen.findByTestId('brief-changed-note')).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('rebuild-options'))
    const dialog = await screen.findByTestId('rebuild-dialog')
    expect(dialog).toHaveTextContent('Earlier options and versions stay in history')
    await userEvent.type(within(dialog).getByLabelText('Option 1 name'), 'Wizard')
    await userEvent.type(within(dialog).getByLabelText('Option 1 direction'), 'Steps')
    await userEvent.type(within(dialog).getByLabelText('Option 2 name'), 'Map')
    await userEvent.type(within(dialog).getByLabelText('Option 2 direction'), 'A map')
    await userEvent.click(within(dialog).getByTestId('build-options'))
    await waitFor(() => expect(m.rebuildOptions).toHaveBeenCalledWith('test', 9, [
      { name: 'Wizard', direction: 'Steps' }, { name: 'Map', direction: 'A map' },
    ]))
  })

  it('is not offered while a job runs', async () => {
    m.getDesign.mockResolvedValue(studio(['a', 'b'], { jobs: [job({ option: 'a', kind: 'apply' })] }))
    m.getOptionsPlan.mockResolvedValue(plan())
    renderPage()
    await screen.findByTestId('tab-a')
    expect(screen.queryByTestId('rebuild-options')).not.toBeInTheDocument()
  })

  it('earlier rounds stay viewable but read-only', async () => {
    m.getDesign.mockResolvedValue(studio(['a', 'b', 'c', 'd']))
    m.getOptionsPlan.mockResolvedValue(round2({ picked: 'c' }))
    renderPage()
    expect(await screen.findByTestId('earlier-rounds')).toHaveTextContent('Earlier rounds (2)')
    expect(screen.getByTestId('pin-mode')).toBeInTheDocument() // the picked c
    await userEvent.click(screen.getByTestId('tab-a'))
    expect(await screen.findByTestId('archived-badge')).toBeInTheDocument()
    expect(screen.getByTestId('apply-hint')).toHaveTextContent('earlier round')
    expect(screen.queryByTestId('pin-mode')).not.toBeInTheDocument()
    expect(screen.getByTestId('chat-blocked')).toHaveTextContent('Earlier round: view only')
    expect(screen.queryByTestId('pick-a')).not.toBeInTheDocument()
    expect(screen.queryByTestId('bring-select')).not.toBeInTheDocument()
  })
})
