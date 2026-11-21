import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ReactFlowProvider } from '@xyflow/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { EditorStoreContext } from '../lib/context'
import { phase5Graph } from '../model/fixtures'
import { createEditorStore } from '../model/store'
import { InspectorBody } from './Inspector'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), listAgents: vi.fn(), listChecks: vi.fn(), getAgent: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const AGENTS = [
  { file: 'agent-planner.md', name: 'Planner', description: '', model: null, role: 'planner' },
  { file: 'agent-coder.md', name: 'Coder', description: '', model: null, role: 'coder' },
  { file: 'agent-researcher.md', name: 'Researcher', description: 'Digs', model: null, role: 'researcher' },
]

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  // cmdk (Combobox) needs these in jsdom
  globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver
  Element.prototype.scrollIntoView ??= () => {}
  m.listRepos.mockResolvedValue(makeList([makeRepo()]))
  m.listAgents.mockResolvedValue(AGENTS)
  m.listChecks.mockResolvedValue([])
  m.getAgent.mockResolvedValue({ ...AGENTS[0], content: '# Planner' })
})

function setup(nodeId: string) {
  const store = createEditorStore(phase5Graph())
  store.getState().selectNode(nodeId)
  renderApp(
    <EditorStoreContext.Provider value={store}>
      <ReactFlowProvider><InspectorBody /></ReactFlowProvider>
    </EditorStoreContext.Provider>,
    { path: '/r/widgets/workflows/dev', route: '/r/:repo/workflows/:id' },
  )
  const node = () => store.getState().graph.nodes.find((n) => n.id === nodeId)!
  return { store, node }
}

describe('inspector: research node', () => {
  it('shows every research field with its defaults and the help text', async () => {
    setup('n_res')
    expect(await screen.findByTestId('research-help')).toHaveTextContent(/Planner sends its research questions/)
    expect(screen.getByTestId('inspector-research-agent')).toHaveTextContent('Built-in researcher')
    expect(screen.getByTestId('inspector-research-model')).toHaveValue('claude-opus-5-5')
    expect(screen.getByTestId('inspector-research-effort')).toHaveTextContent('high')
    expect(screen.getByTestId('inspector-max-agents')).toHaveValue(10)
    expect(screen.getByTestId('inspector-max-rounds')).toHaveValue(2)
    const curl = screen.getByRole('switch', { name: /Allow curl/ })
    expect(curl).not.toBeChecked()
    expect(screen.getByText(/Lets researchers run curl/)).toBeInTheDocument()
  })

  it('steps max agents/rounds within their bounds and clamps typed values', async () => {
    const user = userEvent.setup()
    const { node } = setup('n_res')
    await screen.findByTestId('inspector-max-agents')
    expect(screen.getByRole('button', { name: 'Increase max agents' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'Decrease max agents' }))
    expect(node()).toMatchObject({ max_agents: 9 })
    await user.click(screen.getByRole('button', { name: 'Increase max rounds' }))
    expect(node()).toMatchObject({ max_rounds: 3 })
    const rounds = screen.getByTestId('inspector-max-rounds')
    await user.clear(rounds)
    await user.type(rounds, '9')
    expect(node()).toMatchObject({ max_rounds: 5 })
  })

  it('toggles allow_curl and picks a researcher persona (or the built-in one)', async () => {
    const user = userEvent.setup()
    const { node } = setup('n_res')
    await user.click(await screen.findByRole('switch', { name: /Allow curl/ }))
    expect(node()).toMatchObject({ allow_curl: true })
    await user.click(screen.getByTestId('inspector-research-agent'))
    const list = await screen.findByRole('listbox')
    expect(within(list).queryByText('Coder')).not.toBeInTheDocument()
    await user.click(within(list).getByText('Researcher'))
    expect(node()).toMatchObject({ agent: 'agent-researcher.md' })
    await user.click(screen.getByTestId('inspector-research-agent'))
    await user.click(within(await screen.findByRole('listbox')).getByText('Built-in researcher'))
    expect(node()).toMatchObject({ agent: null })
  })
})

describe('inspector: review node', () => {
  it('explains the pause and edits optional instructions with a markdown preview', async () => {
    const user = userEvent.setup()
    const { node } = setup('n_ask')
    expect(await screen.findByTestId('review-help')).toHaveTextContent(/pauses here until someone answers in mifal or replies on the GitHub/)
    expect(screen.queryByTestId('review-instructions-preview')).not.toBeInTheDocument()
    await user.type(screen.getByTestId('inspector-review-instructions'), 'Be **brief**')
    expect(node()).toMatchObject({ instructions: 'Be **brief**' })
    expect(await screen.findByTestId('review-instructions-preview')).toBeInTheDocument()
    await user.clear(screen.getByTestId('inspector-review-instructions'))
    expect(node()).toMatchObject({ instructions: null })
  })
})

describe('inspector: agent node', () => {
  it('has an Effort select defaulting to inherit and sets/clears it', async () => {
    const user = userEvent.setup()
    const { node } = setup('n_plan')
    const effort = await screen.findByTestId('inspector-effort')
    expect(effort).toHaveTextContent('Default (inherit)')
    await user.click(effort)
    await user.click(await screen.findByRole('option', { name: 'xhigh' }))
    expect(node()).toMatchObject({ effort: 'xhigh' })
    await user.click(screen.getByTestId('inspector-effort'))
    await user.click(await screen.findByRole('option', { name: 'Default (inherit)' }))
    expect(node()).toMatchObject({ effort: null })
  })

  it('lists next steps by role: planner research/ask, coder no changes', async () => {
    const { store } = setup('n_plan')
    const next = await screen.findByRole('region', { name: 'Connections' })
    await waitFor(() => expect(store.getState().agents).toBeNull()) // not synced without the canvas: resolved from edges
    expect(within(next).getByText('done')).toBeInTheDocument()
    store.getState().setAgents(AGENTS.map((a) => ({ file: a.file, role: a.role })))
    await waitFor(() => {
      expect(within(next).getByText('research')).toBeInTheDocument()
      expect(within(next).getByText('ask')).toBeInTheDocument()
    })
    expect(within(next).queryByText('no changes')).not.toBeInTheDocument()
    expect(await screen.findByTestId('planner-help')).toBeInTheDocument()
  })
})
