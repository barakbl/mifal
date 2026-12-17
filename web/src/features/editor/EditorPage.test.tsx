import { configure, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import type { WorkflowDetail, WorkflowGraph, WorkflowType, WorkflowVersion } from '@/lib/api/types'
import { activeSkill, GRILL } from '@/features/skills/testSkills'
import { useView } from './lib/context'
import { useEditorUi } from './lib/ui-store'
import { sampleGraph } from './model/fixtures'
import EditorPage from './EditorPage'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))
vi.mock('@/components/theme-toggle', () => ({ ThemeToggle: () => null }))
// the canvas itself (React Flow) is covered by the model tests; here only what surrounds it
vi.mock('./canvas/Canvas', () => ({
  Canvas: () => {
    const v = useView()
    return <div data-testid="editor-canvas" data-readonly={v.readOnly || undefined} data-compare={v.diff ? 'on' : undefined} />
  },
}))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      listRepos: vi.fn(), listAgents: vi.fn(), listChecks: vi.fn(), listWorkflowTypes: vi.fn(),
      getWorkflow: vi.fn(), getWorkflowVersion: vi.fn(), publishWorkflow: vi.fn(), restoreWorkflowVersion: vi.fn(),
      workflowChat: vi.fn(), activeSkills: vi.fn(), grillQuestions: vi.fn(), grillResearch: vi.fn(), grillFinish: vi.fn(), setActiveVersion: vi.fn(), saveWorkflowDraft: vi.fn(), discardWorkflowDraft: vi.fn(), updateWorkflow: vi.fn(),
    },
  }
})
configure({ asyncUtilTimeout: 4000 }) // the full suite runs these under load
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const TYPES: WorkflowType[] = [
  { id: 'dev', name: 'Development', icon: 'code', color: 'blue', builtin: true, has_template: true, template_count: 1 },
  { id: 'input', name: 'Input', icon: 'gauge', color: 'amber', builtin: true, has_template: true, template_count: 1 },
]

const withExtra = (): WorkflowGraph => {
  const g = sampleGraph()
  g.nodes.push({ id: 'n_join', type: 'join', name: 'Join', position: { x: 0, y: 300 } })
  return g
}

function detail(over: Partial<WorkflowDetail> = {}): WorkflowDetail {
  const v1 = sampleGraph()
  const v2 = withExtra()
  return {
    meta: { id: 'dev', name: 'Development', description: 'Plan, code, review', type: 'dev', created_at: '2026-11-01T00:00:00Z', active_version: 2, filter_labels: [] },
    latest_version: 2,
    has_draft: false,
    draft_updated_at: null,
    node_count: v2.nodes.length,
    counts: { workflow: 'dev', name: 'Development', type: 'dev', active_version: 2, backlog: 0, ready: 0, running: 0, failed: 0, in_review: 0, done: 0, review: 0 },
    issues: [],
    versions: [
      { version: 1, created_at: '2026-11-02T10:00:00Z', note: 'First cut', node_count: v1.nodes.length },
      { version: 2, created_at: '2026-11-10T10:00:00Z', note: null, node_count: v2.nodes.length },
    ],
    draft: null,
    latest: v2,
    import_skipped: [],
    ...over,
  }
}
const version = (n: number, graph: WorkflowGraph): WorkflowVersion => ({ version: n, created_at: '2026-11-02T10:00:00Z', note: null, node_count: graph.nodes.length, graph })

function renderEditor(path = '/r/widgets/workflows/dev') {
  return renderApp(<EditorPage />, { path, route: '/r/:repo/workflows/:id' })
}

beforeEach(() => {
  vi.resetAllMocks()
  useEditorUi.getState().reset()
  stubMatchMedia()
  m.listRepos.mockResolvedValue(makeList([makeRepo()]))
  m.listAgents.mockResolvedValue([])
  m.listChecks.mockResolvedValue([])
  m.activeSkills.mockResolvedValue([])
  m.listWorkflowTypes.mockResolvedValue(TYPES)
  m.getWorkflow.mockResolvedValue(detail())
  m.getWorkflowVersion.mockImplementation(async (_r: string, _id: string, n: number) => version(n, n === 1 ? sampleGraph() : withExtra()))
  m.saveWorkflowDraft.mockResolvedValue({ draft_updated_at: '2026-11-20T10:00:00Z' })
  m.discardWorkflowDraft.mockResolvedValue(undefined)
})

describe('editor: loading and top bar', () => {
  it('shows the workflow name, the version label and no draft for a clean latest version', async () => {
    renderEditor()
    expect(await screen.findByTestId('workflow-name')).toHaveTextContent('Development')
    expect(screen.getByTestId('version-menu')).toHaveTextContent('v2 · active')
    expect(screen.getByTestId('publish-button')).toBeDisabled()
    expect(m.getWorkflow).toHaveBeenCalledWith('widgets', 'dev')
  })

  it('opens the draft when there is one, and labels it Draft', async () => {
    m.getWorkflow.mockResolvedValue(detail({ has_draft: true, draft: sampleGraph(), draft_updated_at: '2026-11-20T09:00:00Z' }))
    renderEditor()
    expect(await screen.findByTestId('version-menu')).toHaveTextContent('Draft')
    expect(screen.getByTestId('editor-root')).toHaveAttribute('data-node-count', String(sampleGraph().nodes.length))
    expect(screen.getByTestId('publish-button')).toBeEnabled()
  })

  it('starts a workflow without versions from Start → End', async () => {
    m.getWorkflow.mockResolvedValue(detail({ latest: null, latest_version: null, versions: [], draft: null, node_count: 0, meta: { ...detail().meta, active_version: null } }))
    renderEditor()
    expect(await screen.findByTestId('version-menu')).toHaveTextContent('Draft')
    expect(screen.getByTestId('editor-root')).toHaveAttribute('data-node-count', '2')
    expect(screen.getByTestId('publish-button')).toBeEnabled()
    expect(screen.getByTestId('publish-button')).toHaveAccessibleName('Publish v1')
  })

  it('shows a not-found state for an unknown workflow', async () => {
    m.getWorkflow.mockRejectedValue(new HttpError(404, 'not found'))
    renderEditor()
    expect(await screen.findByTestId('editor-not-found')).toBeInTheDocument()
  })

  it('edits name, description and type through the details dialog and saves immediately', async () => {
    const user = userEvent.setup()
    m.updateWorkflow.mockResolvedValue(detail({ meta: { ...detail().meta, name: 'Dev flow', type: 'input' } }))
    renderEditor()
    await user.click(await screen.findByTestId('workflow-details-button'))
    const name = await screen.findByTestId('details-name')
    await user.clear(name)
    await user.type(name, 'Dev flow')
    await user.click(screen.getByTestId('details-save'))
    await waitFor(() => expect(m.updateWorkflow).toHaveBeenCalledWith('widgets', 'dev', { name: 'Dev flow' }))
    await waitFor(() => expect(screen.getByTestId('workflow-name')).toHaveTextContent('Dev flow'))
  })
})

describe('editor: publish dialog', () => {
  async function openPublish(user: ReturnType<typeof userEvent.setup>) {
    m.getWorkflow.mockResolvedValue(detail({ has_draft: true, draft: withExtra(), draft_updated_at: '2026-11-20T09:00:00Z', latest: sampleGraph(), latest_version: 2 }))
    renderEditor()
    await user.click(await screen.findByTestId('publish-button'))
    return screen.findByTestId('publish-dialog')
  }

  it('offers the next version number, an optional note, and Activate now checked when the workflow is active', async () => {
    const user = userEvent.setup()
    const dialog = await openPublish(user)
    expect(await screen.findByRole('heading', { name: 'Publish v3' }).catch(() => screen.getByText('Publish v3', { selector: '[data-slot="dialog-title"]' }))).toBeInTheDocument()
    expect(within(dialog).getByTestId('publish-activate')).toBeChecked()
    expect(within(dialog).getByTestId('publish-note')).toHaveValue('')
    expect(within(dialog).getByTestId('publish-summary')).toHaveTextContent('Since v2')
  })

  it('keeps the hint consistent with Activate now when the detail is refetched while the dialog is open', async () => {
    const user = userEvent.setup()
    m.getWorkflow.mockResolvedValue(detail({ has_draft: true, draft: withExtra(), latest: sampleGraph(), latest_version: 2 }))
    const { qc } = renderEditor()
    await user.click(await screen.findByTestId('publish-button'))
    const dialog = await screen.findByTestId('publish-dialog')
    expect(within(dialog).getByTestId('publish-activate')).toBeChecked()
    // an SSE refetch lands with the workflow momentarily inactive (e.g. right after a failed activation)
    const { qk } = await import('@/lib/api/client')
    qc.setQueryData(qk.workflow('widgets', 'dev'), detail({ has_draft: true, draft: withExtra(), meta: { ...detail().meta, active_version: null } }))
    await waitFor(() => expect(screen.getByTestId('version-menu')).toHaveTextContent('Draft'))
    expect(within(dialog).getByTestId('publish-activate')).toBeChecked()
    expect(dialog).toHaveTextContent('New issues run on v3')
    expect(dialog).not.toHaveTextContent('This workflow is inactive')
  })

  it('leaves Activate now unchecked when the workflow is inactive', async () => {
    const user = userEvent.setup()
    m.getWorkflow.mockResolvedValue(detail({ has_draft: true, draft: withExtra(), meta: { ...detail().meta, active_version: null } }))
    renderEditor()
    await user.click(await screen.findByTestId('publish-button'))
    expect(await screen.findByTestId('publish-activate')).not.toBeChecked()
  })

  it('publishes graph, note and activate, then clears the draft', async () => {
    const user = userEvent.setup()
    m.publishWorkflow.mockResolvedValue(detail({ latest_version: 3, draft: null, has_draft: false, meta: { ...detail().meta, active_version: 3 } }))
    const dialog = await openPublish(user)
    await user.type(within(dialog).getByTestId('publish-note'), 'Added a join')
    await user.click(within(dialog).getByTestId('publish-submit'))
    await waitFor(() => expect(m.publishWorkflow).toHaveBeenCalledTimes(1))
    const [repo, id, body] = m.publishWorkflow.mock.calls[0]
    expect([repo, id]).toEqual(['widgets', 'dev'])
    expect(body.note).toBe('Added a join')
    expect(body.activate).toBe(true)
    expect(body.graph.nodes.some((n: { id: string }) => n.id === 'n_join')).toBe(true)
    await waitFor(() => expect(screen.queryByTestId('publish-dialog')).not.toBeInTheDocument())
    expect(screen.getByTestId('version-menu')).toHaveTextContent('v3 · active')
    expect(screen.getByTestId('publish-button')).toBeDisabled()
    const { toast } = await import('sonner')
    expect(toast.success).toHaveBeenCalledWith('Published v3 (active)')
  })

  it('shows activation issues inline on a 422 and writes nothing', async () => {
    const user = userEvent.setup()
    m.publishWorkflow.mockRejectedValue(
      new HttpError(422, 'Cannot activate', {
        detail: 'Cannot activate',
        issues: [{ severity: 'error', code: 'agent-missing', message: 'Planner has no agent', node_id: 'n_plan', edge_id: null }],
      }),
    )
    const dialog = await openPublish(user)
    await user.click(within(dialog).getByTestId('publish-submit'))
    const err = await screen.findByTestId('publish-error')
    expect(within(err).getByText('Planner has no agent')).toBeInTheDocument()
    expect(screen.getByTestId('publish-dialog')).toBeInTheDocument()
    expect(screen.getByTestId('version-menu')).toHaveTextContent('Draft')
    // untick activate and publish without it
    m.publishWorkflow.mockResolvedValue(detail({ latest_version: 3, meta: { ...detail().meta, active_version: 2 } }))
    await user.click(within(screen.getByTestId('publish-dialog')).getByTestId('publish-activate'))
    expect(screen.queryByTestId('publish-error')).not.toBeInTheDocument()
    await user.click(screen.getByTestId('publish-submit'))
    await waitFor(() => expect(m.publishWorkflow).toHaveBeenCalledTimes(2))
    expect(m.publishWorkflow.mock.calls[1][2].activate).toBe(false)
  })
})

describe('editor: version menu and read-only view', () => {
  it('lists the history with active badge, notes and node counts', async () => {
    const user = userEvent.setup()
    renderEditor()
    await user.click(await screen.findByTestId('version-menu'))
    const v2 = await screen.findByTestId('version-item-2')
    const v1 = screen.getByTestId('version-item-1')
    expect(within(v2).getByTestId('version-active-badge')).toBeInTheDocument()
    expect(within(v1).queryByTestId('version-active-badge')).not.toBeInTheDocument()
    expect(v1).toHaveTextContent('First cut')
    expect(v1).toHaveTextContent(`${sampleGraph().nodes.length} nodes`)
  })

  it('opens an old version read-only from the menu', async () => {
    const user = userEvent.setup()
    const { router } = renderEditor()
    await user.click(await screen.findByTestId('version-menu'))
    await user.click(await screen.findByTestId('version-item-1'))
    expect(router.state.location.search).toBe('?v=1')
    expect(await screen.findByTestId('view-banner-title')).toHaveTextContent('Viewing v1 (read-only)')
    expect(screen.getByTestId('editor-canvas')).toHaveAttribute('data-readonly')
    expect(screen.queryByTestId('publish-button')).not.toBeInTheDocument()
    expect(screen.queryByTestId('undo-button')).not.toBeInTheDocument()
    expect(screen.getByTestId('inspector-readonly')).toBeInTheDocument()
    expect(screen.getByTestId('version-menu')).toHaveTextContent('v1')
  })

  it('loads ?v=N directly and goes back to the draft', async () => {
    const user = userEvent.setup()
    const { router } = renderEditor('/r/widgets/workflows/dev?v=1')
    expect(await screen.findByTestId('view-banner')).toBeInTheDocument()
    expect(m.getWorkflowVersion).toHaveBeenCalledWith('widgets', 'dev', 1)
    await user.click(screen.getByTestId('back-to-draft'))
    await waitFor(() => expect(router.state.location.search).toBe(''))
    expect(await screen.findByTestId('publish-button')).toBeInTheDocument()
    expect(screen.getByTestId('editor-canvas')).not.toHaveAttribute('data-readonly')
  })

  it('activates the viewed version', async () => {
    const user = userEvent.setup()
    m.setActiveVersion.mockResolvedValue(detail({ meta: { ...detail().meta, active_version: 1 } }))
    renderEditor('/r/widgets/workflows/dev?v=1')
    await user.click(await screen.findByTestId('activate-version'))
    await waitFor(() => expect(m.setActiveVersion).toHaveBeenCalledWith('widgets', 'dev', { version: 1 }))
    await waitFor(() => expect(screen.queryByTestId('activate-version')).not.toBeInTheDocument())
  })

  it('shows activation issues when activating a viewed version fails with 422', async () => {
    const user = userEvent.setup()
    m.setActiveVersion.mockRejectedValue(
      new HttpError(422, 'invalid', { detail: 'invalid', issues: [{ severity: 'error', code: 'no-end', message: 'No End node', node_id: null, edge_id: null }] }),
    )
    renderEditor('/r/widgets/workflows/dev?v=1')
    await user.click(await screen.findByTestId('activate-version'))
    const dlg = await screen.findByTestId('activation-issues-dialog')
    expect(within(dlg).getByText('No End node')).toBeInTheDocument()
  })

  it('offers no Activate button on the active version', async () => {
    renderEditor('/r/widgets/workflows/dev?v=2')
    expect(await screen.findByTestId('view-banner')).toBeInTheDocument()
    expect(screen.queryByTestId('activate-version')).not.toBeInTheDocument()
    expect(screen.queryByTestId('compare-toggle')).not.toBeInTheDocument()
  })

  it('compares with the active version and lists what changed', async () => {
    const user = userEvent.setup()
    const { router } = renderEditor('/r/widgets/workflows/dev?v=1')
    await user.click(await screen.findByTestId('compare-toggle'))
    expect(router.state.location.search).toContain('compare=1')
    const summary = await screen.findByTestId('compare-summary')
    expect(summary).toHaveTextContent('v1 vs active v2')
    expect(summary).toHaveTextContent('1 removed') // v2 added a join that v1 lacks
    expect(screen.getByTestId('editor-canvas')).toHaveAttribute('data-compare', 'on')
    await user.click(summary)
    const rows = screen.getAllByTestId('compare-row')
    expect(rows.map((r) => r.getAttribute('data-mark'))).toEqual(['removed'])
    expect(rows[0]).toHaveTextContent('Join')
  })
})

describe('editor: restore', () => {
  it('restores a version straight into the draft when none exists', async () => {
    const user = userEvent.setup()
    m.restoreWorkflowVersion.mockResolvedValue(detail({ has_draft: true, draft: sampleGraph() }))
    const { router } = renderEditor('/r/widgets/workflows/dev?v=1')
    await user.click(await screen.findByTestId('restore-version'))
    await waitFor(() => expect(m.restoreWorkflowVersion).toHaveBeenCalledWith('widgets', 'dev', 1))
    await waitFor(() => expect(router.state.location.search).toBe(''))
    // the router state changes before React commits the draft view: wait for the DOM, not just the URL
    await waitFor(() => expect(screen.getByTestId('version-menu')).toHaveTextContent('Draft'))
    await waitFor(() =>
      expect(screen.getByTestId('editor-root')).toHaveAttribute('data-node-count', String(sampleGraph().nodes.length)),
    )
    expect(screen.queryByTestId('restore-version')).not.toBeInTheDocument()
  })

  it('asks before overwriting an existing draft', async () => {
    const user = userEvent.setup()
    m.getWorkflow.mockResolvedValue(detail({ has_draft: true, draft: withExtra() }))
    m.restoreWorkflowVersion.mockResolvedValue(detail({ has_draft: true, draft: sampleGraph() }))
    renderEditor('/r/widgets/workflows/dev?v=1')
    await user.click(await screen.findByTestId('restore-version'))
    expect(m.restoreWorkflowVersion).not.toHaveBeenCalled()
    const dlg = await screen.findByTestId('restore-dialog')
    expect(dlg).toHaveTextContent('Replace the draft with v1?')
    await user.click(within(dlg).getByTestId('restore-confirm'))
    await waitFor(() => expect(m.restoreWorkflowVersion).toHaveBeenCalledWith('widgets', 'dev', 1))
  })
})

describe('editor: chat panel', () => {
  const proposal = (): WorkflowGraph => {
    const g = sampleGraph()
    return { ...g, nodes: g.nodes.slice(0, 2), edges: [] }
  }

  it('opens and closes from the top bar', async () => {
    const user = userEvent.setup()
    renderEditor()
    const button = await screen.findByTestId('chat-button')
    expect(screen.queryByTestId('chat-panel')).not.toBeInTheDocument()
    await user.click(button)
    expect(await screen.findByTestId('chat-panel')).toBeInTheDocument()
    expect(button).toHaveAttribute('aria-pressed', 'true')
    await user.click(screen.getByTestId('chat-close'))
    expect(screen.queryByTestId('chat-panel')).not.toBeInTheDocument()
  })

  it('sends the current graph and history, shows the reply, and applies a proposal undoably', async () => {
    const user = userEvent.setup()
    m.workflowChat.mockResolvedValue({ reply: 'Drop the extra nodes.', proposal: proposal() })
    renderEditor()
    await user.click(await screen.findByTestId('chat-button'))
    await user.type(await screen.findByTestId('chat-input'), 'tips?{Enter}')
    expect(await screen.findByText('Drop the extra nodes.')).toBeInTheDocument()
    const [repo, id, body] = m.workflowChat.mock.calls[0]
    expect([repo, id]).toEqual(['widgets', 'dev'])
    expect(body.messages).toEqual([{ role: 'user', content: 'tips?' }])
    expect(body.graph.nodes).toHaveLength(withExtra().nodes.length)
    expect(screen.getByTestId('chat-proposal-summary')).toHaveTextContent('node')
    await user.click(screen.getByTestId('chat-apply'))
    expect(screen.getByTestId('editor-root')).toHaveAttribute('data-node-count', '2')
    expect(screen.getByTestId('chat-apply')).toBeDisabled()
    await user.click(screen.getByTestId('undo-button'))
    expect(screen.getByTestId('editor-root')).toHaveAttribute('data-node-count', String(withExtra().nodes.length))
  })

  it('Grill me: the edit is applied once, only after the approval, and undoably', async () => {
    const user = userEvent.setup()
    m.grillQuestions.mockResolvedValueOnce({
      questions: [{ id: 'q1', text: 'What if a check fails?', why: '', options: [{ id: 'o1', label: 'Retry' }, { id: 'o2', label: 'Stop' }] }],
    }).mockResolvedValueOnce({ questions: [], done: true })
    m.grillFinish.mockResolvedValue({ summary: 'Retry on failure.', suggestions: ['Add a retry edge'], proposal_draft: null, proposal_graph: proposal() })
    m.activeSkills.mockResolvedValue([GRILL])
    renderEditor()
    await user.click(await screen.findByTestId('chat-button'))
    await user.type(await screen.findByTestId('chat-input'), 'harden it')
    await user.click(await screen.findByRole('button', { name: 'Grill me' }))
    expect(screen.getByTestId('chat-input')).toHaveValue('')
    await user.click(screen.getByTestId('grill-start'))
    await user.click(await screen.findByTestId('grill-option-o1'))
    await user.keyboard('{Enter}{Enter}')
    await screen.findByTestId('grill-summary')
    const [repo, body] = m.grillQuestions.mock.calls[0]
    expect(repo).toBe('widgets')
    expect(body).toMatchObject({ level: 'in_depth', text: 'harden it', context: { kind: 'workflow' } })
    expect(screen.getByTestId('grill-diff')).toHaveTextContent('node')
    expect(screen.getByTestId('editor-root')).toHaveAttribute('data-node-count', String(withExtra().nodes.length))
    await user.click(screen.getByTestId('grill-approve'))
    expect(screen.getByTestId('editor-root')).toHaveAttribute('data-node-count', '2')
    await user.click(screen.getByTestId('undo-button'))
    expect(screen.getByTestId('editor-root')).toHaveAttribute('data-node-count', String(withExtra().nodes.length))
  })

  it('no Grill me button when the skill list does not have it', async () => {
    renderEditor()
    await userEvent.setup().click(await screen.findByTestId('chat-button'))
    await screen.findByTestId('chat-input')
    expect(m.activeSkills).toHaveBeenCalledWith('widgets', 'workflow')
    expect(screen.queryByTestId('skill-bar')).not.toBeInTheDocument()
    expect(screen.queryByText('Grill me')).not.toBeInTheDocument()
  })

  it('a skill runs through the chat, stays loaded with its banner, asks cards, and a proposal still needs Apply', async () => {
    const user = userEvent.setup()
    m.activeSkills.mockResolvedValue([activeSkill('tidy', 'Tidy')])
    m.workflowChat
      .mockResolvedValueOnce({ reply: 'Which scope?', proposal: proposal(), questions: [{ id: 'q1', question: 'Scope?', options: [{ id: 'a', label: 'Small' }] }] })
      .mockResolvedValueOnce({ reply: 'Done.', proposal: null })
    renderEditor()
    await user.click(await screen.findByTestId('chat-button'))
    await user.click(await screen.findByRole('button', { name: 'Tidy with notes' }))
    await user.type(screen.getByLabelText('Notes for Tidy'), 'only nodes')
    await user.click(screen.getByRole('button', { name: 'Run Tidy' }))
    expect(await screen.findByText('Which scope?')).toBeInTheDocument()
    expect(m.workflowChat.mock.calls[0][2].skill).toEqual({ id: 'tidy', args: 'only nodes' })
    expect(screen.getByTestId('skill-banner')).toHaveTextContent('Tidy')
    // the proposal waits for Apply
    expect(screen.getByTestId('editor-root')).toHaveAttribute('data-node-count', String(withExtra().nodes.length))
    await user.click(await screen.findByRole('button', { name: 'Small' }))
    await user.click(screen.getByTestId('question-send'))
    expect(await screen.findByText('Done.')).toBeInTheDocument()
    expect(m.workflowChat.mock.calls[1][2].skill).toEqual({ id: 'tidy', resume: true })
    expect(m.workflowChat.mock.calls[1][2].messages.at(-1).content).toBe('Scope? Small')
    await user.click(screen.getAllByTestId('chat-apply')[0])
    expect(screen.getByTestId('editor-root')).toHaveAttribute('data-node-count', '2')
    await user.click(screen.getByTestId('skill-end'))
    expect(screen.queryByTestId('skill-banner')).not.toBeInTheDocument()
    m.workflowChat.mockResolvedValueOnce({ reply: 'Plain.', proposal: null })
    await user.type(screen.getByTestId('chat-input'), 'hi{Enter}')
    await screen.findByText('Plain.')
    expect(m.workflowChat.mock.calls[2][2].skill).toBeUndefined()
  })

  it('still shows a reply that arrives after an earlier proposal was applied', async () => {
    const user = userEvent.setup()
    let resolve!: (v: { reply: string; proposal: null }) => void
    m.workflowChat
      .mockResolvedValueOnce({ reply: 'First.', proposal: proposal() })
      .mockReturnValueOnce(new Promise((r) => { resolve = r }))
    renderEditor()
    await user.click(await screen.findByTestId('chat-button'))
    await user.type(await screen.findByTestId('chat-input'), 'one{Enter}')
    await screen.findByText('First.')
    await user.type(screen.getByTestId('chat-input'), 'two{Enter}')
    expect(await screen.findByTestId('chat-pending')).toBeInTheDocument()
    await user.click(screen.getByTestId('chat-apply'))
    resolve({ reply: 'Second.', proposal: null })
    expect(await screen.findByText('Second.')).toBeInTheDocument()
    expect(screen.queryByTestId('chat-pending')).not.toBeInTheDocument()
    expect(screen.getByTestId('chat-input')).toBeEnabled()
  })

  it('marks a proposal stale after the graph changed and clears with New chat', async () => {
    const user = userEvent.setup()
    m.workflowChat.mockResolvedValue({ reply: 'Try this.', proposal: proposal() })
    renderEditor()
    await user.click(await screen.findByTestId('chat-button'))
    await user.type(await screen.findByTestId('chat-input'), 'a{Enter}')
    await waitFor(() => expect(screen.getAllByText('Try this.')).toHaveLength(1))
    await user.type(screen.getByTestId('chat-input'), 'b{Enter}')
    await waitFor(() => expect(screen.getAllByText('Try this.')).toHaveLength(2))
    expect(screen.queryByTestId('chat-proposal-stale')).not.toBeInTheDocument()
    await user.click(screen.getAllByTestId('chat-apply')[0])
    expect(screen.getByTestId('chat-proposal-stale')).toBeInTheDocument()
    await user.click(screen.getByTestId('chat-clear'))
    expect(screen.queryByText('Try this.')).not.toBeInTheDocument()
  })

  it('shows an error with a retry that resends without the error message', async () => {
    const user = userEvent.setup()
    m.workflowChat.mockRejectedValueOnce(new Error('boom')).mockResolvedValueOnce({ reply: 'All good.', proposal: null })
    renderEditor()
    await user.click(await screen.findByTestId('chat-button'))
    await user.click(await screen.findByText('Review this workflow'))
    expect(await screen.findByText(/boom/)).toBeInTheDocument()
    await user.click(screen.getByTestId('chat-retry'))
    expect(await screen.findByText('All good.')).toBeInTheDocument()
    expect(m.workflowChat.mock.calls[1][2].messages).toEqual([{ role: 'user', content: 'Review this workflow' }])
    expect(screen.queryByTestId('chat-proposal')).not.toBeInTheDocument()
  })

  it('has no chat button when viewing an old version', async () => {
    renderEditor('/r/widgets/workflows/dev?v=1')
    await screen.findByTestId('view-banner')
    expect(screen.queryByTestId('chat-button')).not.toBeInTheDocument()
  })

  it('opens as a bottom sheet on mobile', async () => {
    const user = userEvent.setup()
    window.matchMedia = ((q: string) => ({
      matches: q.includes('max-width: 767px') || q.includes('max-width: 1279px'), media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {},
    })) as unknown as typeof window.matchMedia
    renderEditor()
    await user.click(await screen.findByTestId('chat-button'))
    const panel = await screen.findByTestId('chat-panel')
    expect(panel.className).toContain('dvh')
    expect(within(panel).getByTestId('chat-input')).toBeInTheDocument()
  })

  it('opens as a bottom sheet on tablet widths so the canvas keeps its room', async () => {
    const user = userEvent.setup()
    window.matchMedia = ((q: string) => ({
      matches: q.includes('max-width: 1279px'), media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {},
    })) as unknown as typeof window.matchMedia
    renderEditor()
    await user.click(await screen.findByTestId('chat-button'))
    const panel = await screen.findByTestId('chat-panel')
    expect(panel.className).toContain('dvh')
    expect(screen.getByTestId('inspector')).toBeInTheDocument()
  })

  it('keeps the typed text while a reply is pending', async () => {
    const user = userEvent.setup()
    stubMatchMedia()
    m.workflowChat.mockReturnValue(new Promise(() => {}))
    renderEditor()
    await user.click(await screen.findByTestId('chat-button'))
    await user.type(await screen.findByTestId('chat-input'), 'one{Enter}')
    await user.type(screen.getByTestId('chat-input'), 'two{Enter}')
    expect(screen.getByTestId('chat-input')).toHaveValue('two')
  })
})
