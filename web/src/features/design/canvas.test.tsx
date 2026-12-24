import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api, HttpError } from '@/lib/api/client'
import type { BriefState, ChatState, DesignOptionState, DesignVersion, OptionsPlan, Pin, StudioJob, StudioState } from '@/lib/api/types'
import DesignStudioPage from './DesignStudioPage'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getDesign: vi.fn(), getBrief: vi.fn(), saveBrief: vi.fn(), approveBrief: vi.fn(), raiseDesignBudget: vi.fn(), closeReview: vi.fn(),
      getDesignOption: vi.fn(), buildDesignOption: vi.fn(), applyDesignChanges: vi.fn(), restoreDesignVersion: vi.fn(),
      getDesignShots: vi.fn(), listPins: vi.fn(), getScreens: vi.fn(), addPin: vi.fn(), patchPin: vi.fn(), getDesignChat: vi.fn(), sendDesignChat: vi.fn(), setShotOverride: vi.fn(), listRepos: vi.fn(),
      getOptionsPlan: vi.fn(), proposeDirections: vi.fn(), startOptions: vi.fn(), rebuildOptions: vi.fn(), pickOption: vi.fn(),
    },
  }
})
import { unreachedChanges } from './pins'
const toasts = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), info: vi.fn() }))
vi.mock('sonner', () => ({ toast: toasts }))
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
  id, kind: 'build', from_version: null, job: 'j1', cost_usd: 1.25, summary: '', unreached: [], shots_checked: false, created_at: '', ...over,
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

function renderPage(path = '/r/test/design/9') {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>
      <MemoryRouter initialEntries={[path]}>
        <Routes><Route path="/r/:repo/design/:issue" element={<DesignStudioPage />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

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
    renderPage('/r/test/design/9?step=options')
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
    expect(await screen.findByTestId('option-status-a')).toHaveTextContent('Building')
    expect(screen.getByTestId('build-progress-a')).toHaveTextContent('of $5.00')
    expect(screen.queryByTestId('build-options')).not.toBeInTheDocument()
  })

  it('shows why a build failed and retries it', async () => {
    m.getDesign.mockResolvedValue(studio([], { jobs: [job({ status: 'failed', error: 'there is no index.html', cost_usd: 0.4 })] }))
    m.getOptionsPlan.mockResolvedValue(plan(['a']))
    m.buildDesignOption.mockResolvedValue(job({ id: 'j2' }))
    renderPage()
    const alert = await within(await screen.findByTestId('option-card-a')).findByRole('alert')
    expect(alert).toHaveTextContent('there is no index.html')
    expect(alert).toHaveTextContent('$0.40')
    await userEvent.click(within(alert).getByTestId('option-retry-a'))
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
    m.getDesign.mockResolvedValue(studio(['v1', 'v2'], { jobs: [job({ status: 'succeeded', cost_usd: 1.25 }), job({ id: 'j2', kind: 'apply', version: 'v2', status: 'succeeded', cost_usd: 0.5, model: 'claude-sonnet-5-5', effort: 'low' })] }))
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
    expect(screen.getByTestId('job-j2-model')).toHaveTextContent('Sonnet 5.5 · low')
    expect(screen.getByTestId('job-j1-model')).toHaveTextContent('Opus 5.5')
  })

  const unreached = [
    { screen: 'Daily start (repo page)', state: '', why: 'the page showed Home' },
    { screen: 'Detail', state: 'Empty', why: 'no such state' },
  ]

  it('lists the states the screenshot pass could not reach, with the count, why and an override', async () => {
    m.getDesign.mockResolvedValue(studio(['v1']))
    m.getDesignOption.mockResolvedValue(option([version('v1', { unreached, shots_checked: true })]))
    m.setShotOverride.mockResolvedValue({})
    m.addPin.mockResolvedValue({})
    renderPage()
    expect(await screen.findByTestId('unreached-title')).toHaveTextContent('2 states could not be reached in this demo')
    expect(screen.getAllByTestId('unreached-why')[0]).toHaveTextContent('the page showed Home')
    await userEvent.click(screen.getAllByTestId('unreached-override-open')[1])
    await userEvent.type(screen.getByTestId('unreached-reason'), 'drawn on request')
    await userEvent.click(screen.getByTestId('unreached-override-save'))
    await waitFor(() => expect(m.setShotOverride).toHaveBeenCalled())
    expect(m.setShotOverride.mock.calls[0]).toContainEqual({ screen: 'Detail', state: 'Empty', reason: 'drawn on request' })
  })

  it('Ask the designer adds one approved change per unreached screen, and no chat message', async () => {
    m.getDesign.mockResolvedValue(studio(['v1']))
    m.getDesignOption.mockResolvedValue(option([version('v1', { unreached, shots_checked: true })]))
    m.addPin.mockResolvedValue({})
    m.getScreens.mockResolvedValue({ screens: [], version: 'v1' })
    renderPage()
    await userEvent.click(await screen.findByTestId('unreached-ask'))
    await waitFor(() => expect(m.addPin).toHaveBeenCalledTimes(2)) // one approved change per screen, on the latest version
    expect(m.sendDesignChat).not.toHaveBeenCalled()
    const [, , , atVersion, body] = m.addPin.mock.calls[0]
    expect(atVersion).toBe('v1')
    expect(body).toMatchObject({ screen: 'Daily start (repo page)', viewport: 'desktop' })
    expect(body.text).toContain('#screen=daily-start')
    expect(m.addPin.mock.calls[1][4]).toMatchObject({ screen: 'Detail', state: 'Empty' })
    expect(m.addPin.mock.calls[1][4].text).toContain('#screen=detail&state=empty')
    await waitFor(() => expect(toasts.success).toHaveBeenCalledWith('Added to the next Apply', expect.anything()))
  })

  it('leaves out an approved screen and a change that is already on the list', async () => {
    m.getDesign.mockResolvedValue(studio(['v1']))
    m.getDesignOption.mockResolvedValue(option([version('v1', { unreached, shots_checked: true })]))
    m.getScreens.mockResolvedValue({ screens: [{ screen: 'Daily start (repo page)', status: 'approved', reason: '', version: 'v1', states: [], open_items: 0, review: 'clean', reviewed_in: 'v1' }], version: 'v1' })
    m.listPins.mockResolvedValue([{ id: 'p1', selector: 'body', rx: 0.5, ry: 0.5, reason: '', created_at: '2026-12-01T10:00:00Z', source: 'you', status: 'approved', applied_in: null, text: unreachedChanges(['Detail · Empty'])[0].text }])
    m.addPin.mockResolvedValue({})
    renderPage()
    await userEvent.click(await screen.findByTestId('unreached-ask'))
    await waitFor(() => expect(toasts.info).toHaveBeenCalledWith('Nothing new to add', expect.anything()))
    expect(m.addPin).not.toHaveBeenCalled()
  })

  it('reloads the changes and says how many were added when one fails', async () => {
    m.getDesign.mockResolvedValue(studio(['v1']))
    m.getDesignOption.mockResolvedValue(option([version('v1', { unreached, shots_checked: true })]))
    m.getScreens.mockResolvedValue({ screens: [], version: 'v1' })
    m.listPins.mockResolvedValue([])
    m.addPin.mockResolvedValueOnce({}).mockRejectedValueOnce(new Error('job running'))
    renderPage()
    await userEvent.click(await screen.findByTestId('unreached-ask'))
    await waitFor(() => expect(toasts.error).toHaveBeenCalledWith('Could not add the change', { description: expect.stringContaining('1 of 2') }))
  })

  it('disables the ask with the reason while a job runs', async () => {
    m.getDesign.mockResolvedValue(studio(['v1']))
    m.getDesignOption.mockResolvedValue({
      ...option([version('v1', { unreached, shots_checked: true })]),
      building: job({ id: 'j1', kind: 'apply', version: 'v2', cap_usd: 2 }),
    } as never)
    renderPage()
    expect(await screen.findByTestId('unreached-ask')).toBeDisabled()
    expect(m.addPin).not.toHaveBeenCalled()
  })

  it('shows no box before the shots were taken or when every state was reached', async () => {
    m.getDesign.mockResolvedValue(studio(['v1']))
    m.getDesignOption.mockResolvedValue(option([version('v1', { unreached, shots_checked: false })]))
    renderPage()
    await screen.findByTestId('demo-frame')
    expect(screen.queryByTestId('version-warnings')).not.toBeInTheDocument()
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

  it('asks to reopen the approved screens before it applies, and sends them with Reopen and apply', async () => {
    two()
    m.listPins.mockResolvedValue([pin('p1', { screen: 'Main screen' })])
    m.applyDesignChanges.mockRejectedValueOnce(new HttpError(409, 'frozen', { reason: 'screen_frozen', screens: ['Main screen'] })).mockResolvedValue(job())
    renderPage()
    const apply = await screen.findByTestId('apply-changes')
    await waitFor(() => expect(apply).toBeEnabled())
    await userEvent.click(apply)
    expect(await screen.findByTestId('reopen-apply')).toHaveTextContent('These changes are about 1 approved screen. Reopen it and apply?')
    expect(toasts.error).not.toHaveBeenCalled()
    await userEvent.click(screen.getByTestId('reopen-apply-confirm'))
    await waitFor(() => expect(m.applyDesignChanges).toHaveBeenLastCalledWith('test', 9, 'a', { version: 'v2', reopen: ['Main screen'] }))
  })

  it('shows an empty changes list that points to the focus view, and Apply is disabled with its hint', async () => {
    two()
    renderPage()
    expect(await screen.findByTestId('pins-empty')).toHaveTextContent('full screen')
    expect(screen.getByTestId('apply-changes')).toBeDisabled()
    expect(screen.getByTestId('apply-hint')).toHaveTextContent('Approve changes on the list')
    expect(screen.queryByTestId('pin-mode')).not.toBeInTheDocument()
  })

  it('Open full screen opens the focus view of this option and version in a new tab', async () => {
    two()
    renderPage()
    const link = await screen.findByTestId('open-focus')
    expect(link).toHaveAttribute('href', '/r/test/design/9/view?option=a&version=v2')
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', expect.stringContaining('noopener'))
    await userEvent.selectOptions(screen.getByTestId('version-select'), 'v1')
    expect(screen.getByTestId('open-focus')).toHaveAttribute('href', '/r/test/design/9/view?option=a&version=v1')
  })

  it('lists every screen and state of the brief, each opening the focus view there', async () => {
    two()
    m.getBrief.mockResolvedValue(brief({ markdown: '# T\n\n## Screens\n- **Main**: list\n  - Empty\n  - Error\n- **Detail**: one\n\n## Goals\n- x\n' }))
    m.getDesignShots.mockResolvedValue({ status: 'ok', error: '', shots: [], made_at: '', unreached: [{ screen: 'Main', state: 'Error' }] })
    renderPage()
    const list = await screen.findByTestId('screens-list')
    await waitFor(() => expect(within(list).getAllByRole('listitem')).toHaveLength(3))
    expect(within(list).getAllByRole('listitem').map((li) => li.textContent)).toEqual(['Main · Empty', 'Main · Errornot reached', 'Detail'])
    expect(within(list).getByLabelText('Open Main · Error full screen')).toHaveAttribute('href', '/r/test/design/9/view?option=a&version=v2&screen=Main&state=Error')
  })

  it('a running apply job disables changes and shows the job', async () => {
    m.getDesign.mockResolvedValue(studio(['v1']))
    m.getDesignOption.mockResolvedValue(option([version('v1')], { building: job({ id: 'j4', kind: 'apply', version: 'v2', cap_usd: 2 }) }))
    m.listPins.mockResolvedValue([pin('p1')])
    renderPage()
    expect(await screen.findByTestId('design-working')).toHaveTextContent('Applying changes into v2')
  })

  it('Apply changes is on the overview too: enabled with approved changes, and the new version shows when it is ready', async () => {
    m.getDesign.mockResolvedValue(studio(['v1']))
    m.getDesignOption.mockResolvedValue(option([version('v1')]))
    m.listPins.mockResolvedValue([pin('p1'), pin('p2')])
    m.applyDesignChanges.mockResolvedValue(job({ id: 'j5', kind: 'apply', version: 'v2', cap_usd: 2 }))
    renderPage()
    const button = await screen.findByTestId('apply-changes')
    await waitFor(() => expect(button).toBeEnabled())
    expect(button).toHaveTextContent('Apply 2 changes')
    expect(screen.getByTestId('apply-hint')).toHaveTextContent('Makes v2')
    expect(screen.getByTestId('review-waiting')).toHaveTextContent('2 approved changes are waiting: apply them to make v2')
    expect(screen.getByTestId('demo-frame')).toHaveAttribute('src', expect.stringContaining('/a/v1/index.html'))
    m.getDesign.mockResolvedValue(studio(['v1', 'v2']))
    m.getDesignOption.mockResolvedValue(option([version('v1'), version('v2', { kind: 'apply', from_version: 'v1' })]))
    await userEvent.click(button)
    await waitFor(() => expect(m.applyDesignChanges).toHaveBeenCalled())
    await waitFor(() => expect(screen.getByTestId('demo-frame')).toHaveAttribute('src', expect.stringContaining('/a/v2/index.html')))
  })

  it('Apply is disabled with its hint while a job runs, and the progress shows on the overview', async () => {
    m.getDesign.mockResolvedValue(studio(['v1']))
    m.getDesignOption.mockResolvedValue(option([version('v1')], { building: job({ id: 'j4', kind: 'apply', version: 'v2', cap_usd: 2 }) }))
    m.listPins.mockResolvedValue([pin('p1')])
    renderPage()
    expect(await screen.findByTestId('design-working')).toHaveTextContent('Applying changes into v2')
    expect(screen.getByTestId('apply-changes')).toBeDisabled()
    expect(screen.getByTestId('apply-hint')).toHaveTextContent('A job is running.')
  })

  it('an option whose build succeeded but has no version yet offers no second build', async () => {
    m.getDesign.mockResolvedValue(studio([], { jobs: [job({ status: 'succeeded' })] }))
    m.getOptionsPlan.mockResolvedValue(plan(['a']))
    renderPage()
    expect(await screen.findByTestId('option-status-a')).toHaveTextContent('Building')
    expect(screen.queryByTestId('option-build-a')).not.toBeInTheDocument()
  })

  it('an older version is read-only and can be restored as a new version', async () => {
    two()
    m.restoreDesignVersion.mockResolvedValue(version('v3', { kind: 'restore', from_version: 'v1' }))
    renderPage()
    await userEvent.selectOptions(await screen.findByTestId('version-select'), 'v1')
    expect(screen.getByTestId('demo-frame')).toHaveAttribute('src', expect.stringContaining('/a/v1/index.html'))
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
    expect(frames.every((f) => f.getAttribute('sandbox') === 'allow-scripts allow-forms')).toBe(true)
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
