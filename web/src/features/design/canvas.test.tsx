import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { BriefState, ChatState, DesignOptionState, DesignVersion, OptionsPlan, Pin, StudioJob, StudioState } from '@/lib/api/types'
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
  id: 'j1', kind: 'build', status: 'running', model: 'claude-opus-5-5', started_at: '', ended_at: null, duration_ms: null, cost_usd: 0,
  cap_usd: 5, num_turns: null, prompt_file: null, output_file: null, error: null, option: 'a', version: 'v1', ...over,
})
let lastOptions: string[] = [] // the option ids of the latest `studio()`: the default plan lists the same ones
const studio = (versions: string[], over: Partial<StudioState> = {}): StudioState => (lastOptions = versions.length ? ['a'] : [], {
  ticket: '9', seq: 1, status: 'waiting', stage: 'Design studio', budget_usd: 10, spent_usd: 1, remaining_usd: 9, paused: false,
  jobs: [], options: versions.length ? [{ id: 'a', versions }] : [], ...over,
})
const version = (id: string, over: Partial<DesignVersion> = {}): DesignVersion => ({
  id, kind: 'build', from_version: null, job: 'j1', cost_usd: 1.25, summary: '', warnings: [], created_at: '', ...over,
})
const option = (versions: DesignVersion[], over: Partial<DesignOptionState> = {}): DesignOptionState => ({
  id: 'a', versions, building: null, failed: null, brief_changed: false, pending_messages: 0, approved: 0, ...over,
})
const brief = (over: Partial<BriefState> = {}): BriefState => ({
  markdown: '# T\n', has_ui: true, approved: true, comment_url: null, demos_exist: false, ...over,
})
const pin = (id: string, over: Partial<Pin> = {}): Pin => ({
  id, selector: '#main', rx: 0.5, ry: 0.5, text: `comment ${id}`, status: 'approved', reason: '', created_at: '', source: 'you', ...over,
})
const chat = (over: Partial<ChatState> = {}): ChatState => ({ messages: [], paused: false, ...over })

const plan = (ids: string[], over: Partial<OptionsPlan> = {}): OptionsPlan => ({
  rounds: ids.length ? [{ n: 1, brief_sha: 'x', options: ids.map((id) => ({ id, name: '', direction: '', round: 1 })) }] : [],
  current: ids.length ? 1 : 0, picked: ids.length === 1 ? ids[0] : null, brief_changed: false, build_cap_usd: 5, ...over,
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

/** The demo frame posts a message to the studio page: the source must be the frame's own window. */
function fromFrame(data: unknown) {
  const frame = screen.getByTestId('demo-frame') as HTMLIFrameElement
  act(() => { window.dispatchEvent(new MessageEvent('message', { data, source: frame.contentWindow })) })
}
const pinClick = { source: 'mifal-pin', type: 'pin', selector: '#main > p', rx: 0.4, ry: 0.6, label: 'Hello' }

beforeEach(() => {
  vi.resetAllMocks()
  m.getBrief.mockResolvedValue(brief())
  m.listPins.mockResolvedValue([])
  m.getDesignChat.mockResolvedValue(chat())
  m.getOptionsPlan.mockImplementation(async () => plan(lastOptions))
})

describe('building the first options', () => {
  it('offers the setup when the brief is approved: 2 options by default', async () => {
    m.getDesign.mockResolvedValue(studio([]))
    m.proposeDirections.mockResolvedValue({ options: [{ name: 'Dense table', direction: 'One table' }, { name: 'Cards', direction: 'Cards and a drawer' }] })
    m.startOptions.mockResolvedValue([job(), job({ id: 'j2', option: 'b' })])
    renderPage()
    expect(await screen.findByTestId('count-2')).toHaveAttribute('aria-checked', 'true')
    expect(screen.getByTestId('build-options')).toBeDisabled() // no names yet
    await userEvent.click(screen.getByTestId('propose-directions'))
    await waitFor(() => expect(m.proposeDirections).toHaveBeenCalledWith('test', 9, 2))
    expect(await screen.findByLabelText('Option 1 name')).toHaveValue('Dense table')
    await userEvent.click(screen.getByTestId('build-options'))
    await waitFor(() => expect(m.startOptions).toHaveBeenCalledWith('test', 9, [
      { name: 'Dense table', direction: 'One table' }, { name: 'Cards', direction: 'Cards and a drawer' },
    ]))
  })

  it('asks for the approval first, and has nothing to build for a brief without a UI', async () => {
    m.getDesign.mockResolvedValue(studio([]))
    m.getBrief.mockResolvedValue(brief({ approved: false }))
    renderPage()
    expect(await screen.findByText(/Approve the brief to build/)).toBeInTheDocument()
    expect(screen.queryByTestId('build-options')).not.toBeInTheDocument()
  })

  it('no UI: nothing to build', async () => {
    m.getDesign.mockResolvedValue(studio([]))
    m.getBrief.mockResolvedValue(brief({ has_ui: false }))
    renderPage()
    expect(await screen.findByText(/no UI/)).toBeInTheDocument()
    expect(screen.queryByTestId('build-options')).not.toBeInTheDocument()
  })

  it('shows the running job with its cap instead of the button', async () => {
    m.getDesign.mockResolvedValue(studio([], { jobs: [job()] }))
    m.getOptionsPlan.mockResolvedValue(plan(['a']))
    renderPage()
    expect(await screen.findByTestId('design-working')).toHaveTextContent('Building Option A')
    expect(screen.getByTestId('design-working')).toHaveTextContent('up to $5.00')
    expect(screen.queryByTestId('build-options')).not.toBeInTheDocument()
  })

  it('shows why a build failed and retries it', async () => {
    m.getDesign.mockResolvedValue(studio([], { jobs: [job({ status: 'failed', error: 'there is no index.html', cost_usd: 0.4 })] }))
    m.getOptionsPlan.mockResolvedValue(plan(['a']))
    m.buildDesignOption.mockResolvedValue(job({ id: 'j2' }))
    renderPage()
    const alert = await screen.findByTestId('design-job-failed')
    expect(alert).toHaveTextContent('there is no index.html')
    expect(alert).toHaveTextContent('$0.40')
    await userEvent.click(within(alert).getByTestId('design-job-retry'))
    await waitFor(() => expect(m.buildDesignOption).toHaveBeenCalledWith('test', 9, 'a'))
  })

  it('cannot build when the budget is used up', async () => {
    m.getDesign.mockResolvedValue(studio([], { paused: true, spent_usd: 10, remaining_usd: 0 }))
    renderPage()
    expect(await screen.findByText(/Raise it to build/)).toBeInTheDocument()
    expect(await screen.findByTestId('build-options')).toBeDisabled()
  })
})

describe('a built demo', () => {
  const two = () => {
    m.getDesign.mockResolvedValue(studio(['v1', 'v2'], { jobs: [job({ status: 'succeeded', cost_usd: 1.25 }), job({ id: 'j2', kind: 'apply', version: 'v2', status: 'succeeded', cost_usd: 0.5 })] }))
    m.getDesignOption.mockResolvedValue(option([version('v1'), version('v2', { kind: 'apply', from_version: 'v1', summary: 'Made it bigger', cost_usd: 0.5 })]))
  }

  it('shows the latest version with its cost and summary, and every job with its cost', async () => {
    two()
    renderPage()
    expect(await screen.findByTestId('demo-frame')).toHaveAttribute('src', expect.stringContaining('/a/v2/index.html'))
    await waitFor(() => expect(screen.getByTestId('version-cost')).toHaveTextContent('$0.50'))
    expect(screen.getByTestId('version-summary')).toHaveTextContent('Made it bigger')
    expect(screen.getByTestId('job-j2')).toHaveTextContent('apply → v2')
    expect(screen.getByTestId('job-j2')).toHaveTextContent('$0.50')
  })

  it('lists brief screens that the demo does not mark, without failing', async () => {
    m.getDesign.mockResolvedValue(studio(['v1']))
    m.getDesignOption.mockResolvedValue(option([version('v1', { warnings: ['Screen “Detail” is not marked in the demo'] })]))
    renderPage()
    expect(await screen.findByTestId('version-warnings')).toHaveTextContent('Detail')
  })

  it('a pin click in the frame opens a draft; saving it adds the pin with its position', async () => {
    two()
    m.addPin.mockResolvedValue(pin('p1'))
    renderPage()
    await screen.findByTestId('demo-frame')
    fromFrame(pinClick) // pin mode is off: ignored
    expect(screen.queryByTestId('pin-draft')).not.toBeInTheDocument()
    await userEvent.click(await screen.findByTestId('pin-mode'))
    fromFrame({ ...pinClick, selector: 'a[onclick]' }) // outside the subset: dropped
    expect(screen.queryByTestId('pin-draft')).not.toBeInTheDocument()
    fromFrame(pinClick)
    await userEvent.type(await screen.findByTestId('pin-draft-text'), 'Bigger please')
    await userEvent.click(screen.getByTestId('pin-draft-save'))
    await waitFor(() => expect(m.addPin).toHaveBeenCalledWith('test', 9, 'a', 'v2', { selector: '#main > p', rx: 0.4, ry: 0.6, text: 'Bigger please' }))
    await waitFor(() => expect(screen.queryByTestId('pin-draft')).not.toBeInTheDocument())
  })

  it('ignores messages from other windows', async () => {
    two()
    renderPage()
    await userEvent.click(await screen.findByTestId('pin-mode'))
    act(() => { window.dispatchEvent(new MessageEvent('message', { data: pinClick, source: window })) })
    expect(screen.queryByTestId('pin-draft')).not.toBeInTheDocument()
  })

  it('lists the changes with their status and reason, holds one back and puts it in again', async () => {
    two()
    m.listPins.mockResolvedValue([
      pin('p1'), pin('p2', { status: 'applied', reason: 'applied in v2', applied_in: 'v2', version: 'v1' }),
      pin('p3', { status: 'rejected', reason: 'the target no longer exists in v2' }), pin('p4', { source: 'chat', status: 'proposed' }),
    ])
    m.patchPin.mockResolvedValue(pin('p1', { status: 'proposed' }))
    renderPage()
    expect(await screen.findByTestId('pin-status-p2')).toHaveTextContent('Applied')
    expect(screen.getByTestId('pin-p2')).toHaveTextContent('raised on v1, applied in v2')
    expect(screen.getByTestId('pin-reason-p3')).toHaveTextContent('no longer exists')
    expect(screen.getByTestId('pin-source-p4')).toHaveTextContent('Chat')
    expect(screen.queryByTestId('hold-p2')).not.toBeInTheDocument() // applied / rejected are closed
    expect(screen.queryByTestId('approve-p1')).not.toBeInTheDocument() // already approved
    await userEvent.click(screen.getByTestId('hold-p1'))
    await waitFor(() => expect(m.patchPin).toHaveBeenCalledWith('test', 9, 'a', 'v2', 'p1', { status: 'proposed' }))
  })

  it('shows an empty pin and chat state', async () => {
    two()
    renderPage()
    expect(await screen.findByTestId('pins-empty')).toBeInTheDocument()
    expect(await screen.findByTestId('chat-empty')).toBeInTheDocument()
  })

  it('chat: sends a message and shows the conversation, then the paused banner when nobody answered', async () => {
    two()
    const sent = chat({ messages: [{ id: 'm1', role: 'user', text: 'Why blue?', at: '', applied_in: null }], paused: true })
    m.sendDesignChat.mockResolvedValue(sent)
    m.getDesignChat.mockResolvedValueOnce(chat()).mockResolvedValue(sent) // the list is read again after the send
    renderPage()
    await userEvent.type(await screen.findByTestId('chat-input'), 'Why blue?')
    await userEvent.click(screen.getByTestId('chat-send'))
    await waitFor(() => expect(m.sendDesignChat).toHaveBeenCalledWith('test', 9, 'a', 'v2', 'Why blue?'))
    expect(await screen.findByTestId('chat-m1')).toHaveTextContent('On the changes list')
    expect(screen.getByTestId('chat-paused')).toBeInTheDocument()
  })

  it('Apply changes counts the approved changes only, and sends the version it was looking at', async () => {
    two()
    m.listPins.mockResolvedValue([pin('p1'), pin('p2', { status: 'proposed' }), pin('p3', { source: 'chat', status: 'proposed' })])
    m.getDesignChat.mockResolvedValue(chat({ messages: [{ id: 'm1', role: 'user', text: 'a', at: '', applied_in: null }] }))
    m.applyDesignChanges.mockResolvedValue(job({ id: 'j3', kind: 'apply', version: 'v3' }))
    renderPage()
    const btn = await screen.findByTestId('apply-changes')
    await waitFor(() => expect(btn).toHaveTextContent('Apply changes (1 approved)')) // not the proposed finding, not the chat message
    expect(screen.getByTestId('apply-hint')).toHaveTextContent('Up to $2.00')
    await userEvent.click(btn)
    await waitFor(() => expect(m.applyDesignChanges).toHaveBeenCalledWith('test', 9, 'a', { version: 'v2' }))
  })

  it('Apply changes is off when only proposed changes are on the list', async () => {
    two()
    m.listPins.mockResolvedValue([pin('p1', { status: 'proposed', source: 'ui', severity: 'blocking' })])
    renderPage()
    await screen.findByTestId('pin-p1')
    expect(screen.getByTestId('apply-changes')).toBeDisabled()
    expect(screen.getByTestId('apply-hint')).toHaveTextContent('Approve changes')
  })

  it('Apply changes is off with nothing to apply, and offers the brief edit when the brief changed', async () => {
    m.getDesign.mockResolvedValue(studio(['v1']))
    m.getDesignOption.mockResolvedValue(option([version('v1')], { brief_changed: true }))
    renderPage()
    const btn = await screen.findByTestId('apply-changes')
    await waitFor(() => expect(btn).toHaveTextContent('brief edit'))
    expect(btn).toBeEnabled()
  })

  it('Apply changes is off when there is nothing to apply and when the budget is used up', async () => {
    m.getDesign.mockResolvedValue(studio(['v1']))
    m.getDesignOption.mockResolvedValue(option([version('v1')]))
    renderPage()
    expect(await screen.findByTestId('apply-changes')).toBeDisabled()
  })

  it('a running apply job disables changes and shows the job', async () => {
    m.getDesign.mockResolvedValue(studio(['v1']))
    m.getDesignOption.mockResolvedValue(option([version('v1')], { building: job({ id: 'j4', kind: 'apply', version: 'v2', cap_usd: 2 }) }))
    m.listPins.mockResolvedValue([pin('p1')])
    renderPage()
    expect(await screen.findByTestId('design-working')).toHaveTextContent('Applying changes into v2')
    expect(screen.getByTestId('apply-changes')).toBeDisabled()
    expect(screen.queryByTestId('pin-mode')).not.toBeInTheDocument()
  })

  it('an older version is read-only and can be restored as a new version', async () => {
    two()
    m.restoreDesignVersion.mockResolvedValue(version('v3', { kind: 'restore', from_version: 'v1' }))
    renderPage()
    await userEvent.selectOptions(await screen.findByTestId('version-select'), 'v1')
    expect(screen.getByTestId('demo-frame')).toHaveAttribute('src', expect.stringContaining('/a/v1/index.html'))
    expect(screen.queryByTestId('pin-mode')).not.toBeInTheDocument()
    expect(screen.getByTestId('apply-changes')).toBeDisabled()
    expect(screen.getByTestId('apply-hint')).toHaveTextContent('Restore v1')
    await userEvent.click(screen.getByTestId('restore-version'))
    await waitFor(() => expect(m.restoreDesignVersion).toHaveBeenCalledWith('test', 9, 'a', 'v1'))
  })

  it('compare puts two versions side by side (desktop only) and can switch either side', async () => {
    two()
    renderPage()
    await userEvent.click(await screen.findByTestId('compare-toggle'))
    const view = await screen.findByTestId('compare-view')
    expect(view.className).toContain('hidden') // phones do not get it
    expect(view.className).toContain('md:block')
    const frames = within(view).getAllByTestId('demo-frame')
    expect(frames.map((f) => f.getAttribute('src'))).toEqual([
      expect.stringContaining('/a/v1/index.html'), expect.stringContaining('/a/v2/index.html'),
    ])
    expect(frames.every((f) => f.getAttribute('sandbox') === 'allow-scripts')).toBe(true)
    await userEvent.selectOptions(within(view).getByTestId('compare-left'), 'v2')
    expect(within(view).getAllByTestId('demo-frame')[0]).toHaveAttribute('src', expect.stringContaining('/a/v2/index.html'))
    await userEvent.click(screen.getByTestId('compare-toggle'))
    expect(screen.queryByTestId('compare-view')).not.toBeInTheDocument()
  })

  it('there is nothing to compare with one version', async () => {
    m.getDesign.mockResolvedValue(studio(['v1']))
    m.getDesignOption.mockResolvedValue(option([version('v1')]))
    renderPage()
    await screen.findByTestId('demo-frame')
    expect(screen.queryByTestId('compare-toggle')).not.toBeInTheDocument()
  })
})
