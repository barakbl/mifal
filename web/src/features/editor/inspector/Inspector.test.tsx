import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ReactFlowProvider } from '@xyflow/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { WorkflowNode } from '@/lib/api/types'
import { EditorStoreContext, ViewContext } from '../lib/context'
import { phase5Graph, sampleAgents } from '../model/fixtures'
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
  const graph = phase5Graph()
  graph.nodes.push({ id: 'n_studio', type: 'studio', name: 'Design studio', position: { x: 640, y: 400 }, instructions: null })
  const store = createEditorStore(graph)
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

describe('inspector: studio node', () => {
  it('sets and clears the Build and Changes model and effort', async () => {
    const user = userEvent.setup()
    const { node } = setup('n_studio')
    for (const g of ['build', 'apply'] as const) {
      const model = await screen.findByTestId(`inspector-studio-${g}-model`)
      await user.type(model, 'claude-x')
      expect(node()).toMatchObject({ [`${g}_model`]: 'claude-x' })
      await user.clear(model)
      expect(node()).toMatchObject({ [`${g}_model`]: null })
      const effort = screen.getByTestId(`inspector-studio-${g}-effort`)
      expect(effort).toHaveTextContent('Default')
      await user.click(effort)
      await user.click(await screen.findByRole('option', { name: 'xhigh' }))
      expect(node()).toMatchObject({ [`${g}_effort`]: 'xhigh' })
      await user.click(screen.getByTestId(`inspector-studio-${g}-effort`))
      await user.click(await screen.findByRole('option', { name: 'Default' }))
      expect(node()).toMatchObject({ [`${g}_effort`]: null })
    }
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

  it('sets and clears the "run only when these paths change" globs', async () => {
    const user = userEvent.setup()
    const { node } = setup('n_plan')
    const field = await screen.findByTestId('inspector-paths')
    expect(field).toHaveValue('')
    await user.type(field, 'web/**, docs/**,')
    expect(field).toHaveValue('web/**, docs/**,') // the separator is not eaten while typing
    expect(node()).toMatchObject({ paths: ['web/**', 'docs/**'] })
    await user.clear(field)
    expect(node()).toMatchObject({ paths: null })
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

describe('inspector: edited built-in agent', () => {
  it('says a newer built-in version exists only when the API says so', async () => {
    m.getAgent.mockResolvedValue({ ...AGENTS[0], content: '# mine', newer_builtin: true })
    setup('n_plan')
    expect(await screen.findByText('You edited this file. A newer built-in version exists.')).toBeInTheDocument()
  })

  it('shows nothing for an unedited file', async () => {
    m.getAgent.mockResolvedValue({ ...AGENTS[0], content: '# Planner' })
    setup('n_plan')
    await screen.findByTestId('inspector-agent-select')
    await waitFor(() => expect(m.getAgent).toHaveBeenCalled())
    expect(screen.queryByTestId('agent-newer-builtin')).not.toBeInTheDocument()
  })
})

describe('inspector: check node', () => {
  const CHECKS = [{ id: 1, path: 'run-tests.sh', missing: false }, { id: 2, path: 'lint.sh', missing: false }]
  beforeEach(() => {
    m.listChecks.mockResolvedValue(CHECKS)
    m.getCheck = vi.fn().mockResolvedValue({ ...CHECKS[0], content: '#!/bin/sh\necho ok' })
  })

  it('lists the repo kinds above the specific scripts, each under its own heading', async () => {
    const user = userEvent.setup()
    setup('n_tests')
    await user.click(await screen.findByTestId('inspector-check-select'))
    const listbox = await screen.findByRole('listbox')
    const headings = Array.from(listbox.querySelectorAll('[cmdk-group-heading]')).map((h) => h.textContent)
    expect(headings).toEqual(["Repo's check (follows the profile)", 'Specific script'])
    for (const k of ['test', 'lint', 'typecheck', 'build']) expect(within(listbox).getByTestId(`inspector-check-select-option-kind:${k}`)).toBeInTheDocument()
    expect(within(listbox).getByTestId('inspector-check-select-option-1')).toBeInTheDocument()
    const all = Array.from(listbox.querySelectorAll('[cmdk-item]')).map((e) => e.getAttribute('data-testid'))
    expect(all.indexOf('inspector-check-select-option-kind:build')).toBeLessThan(all.indexOf('inspector-check-select-option-1'))
  })

  it('choosing a kind sets check_kind and clears check_id; choosing a script does the reverse', async () => {
    const user = userEvent.setup()
    const { node } = setup('n_tests')
    await user.click(await screen.findByTestId('inspector-check-select'))
    await user.click(await screen.findByTestId('inspector-check-select-option-kind:typecheck'))
    expect(node()).toMatchObject({ check_kind: 'typecheck', check_id: null })
    expect(screen.getByTestId('inspector-check-select')).toHaveTextContent('Typecheck')
    expect(screen.getByTestId('check-kind-note')).toBeInTheDocument()
    expect(screen.queryByTestId('check-preview')).toBeNull()
    await user.click(screen.getByTestId('inspector-check-select'))
    await user.click(await screen.findByTestId('inspector-check-select-option-2'))
    expect(node()).toMatchObject({ check_kind: null, check_id: 2 })
    expect(screen.queryByTestId('check-kind-note')).toBeNull()
  })
})

describe('inspector: reviewer web access', () => {
  function setupAgent(nodeId: string, agent: string, readOnly = false) {
    const store = createEditorStore(phase5Graph())
    store.getState().setAgents([...sampleAgents, { file: 'agent-docs.md', role: 'reviewer' }] as typeof sampleAgents)
    store.getState().updateNode(nodeId, { agent })
    store.getState().selectNode(nodeId)
    renderApp(
      <EditorStoreContext.Provider value={store}>
        <ViewContext.Provider value={{ readOnly, version: readOnly ? 2 : null, diff: null, compare: { baseVersion: null, on: false, loading: false, toggle: () => {} } }}>
          <ReactFlowProvider><InspectorBody /></ReactFlowProvider>
        </ViewContext.Provider>
      </EditorStoreContext.Provider>,
      { path: '/r/widgets/workflows/dev', route: '/r/:repo/workflows/:id' },
    )
    return { store, node: () => store.getState().graph.nodes.find((n) => n.id === nodeId)! }
  }

  it('shows the switch on a reviewer node and toggles allow_curl', async () => {
    const user = userEvent.setup()
    const { node } = setupAgent('n_code', 'agent-reviewer.md')
    const sw = await screen.findByRole('switch', { name: /Allow read-only web access \(curl GET\)/ })
    expect(sw).not.toBeChecked()
    expect(screen.getByText(/Reviewers can fetch live pages and APIs with GET/)).toBeInTheDocument()
    await user.click(sw)
    expect(node()).toMatchObject({ allow_curl: true })
    await user.click(screen.getByTestId('inspector-allow-curl'))
    expect(node()).toMatchObject({ allow_curl: false })
  })

  it('shows "Run on" on a reviewer node, sets run_on and clears it (#739)', async () => {
    const user = userEvent.setup()
    const { node } = setupAgent('n_code', 'agent-reviewer.md')
    const field = await screen.findByTestId('inspector-run-on')
    expect(field).toHaveTextContent('Default (panel rule)')
    await user.click(field)
    await user.click(await screen.findByRole('option', { name: 'Every change' }))
    expect(node()).toMatchObject({ run_on: 'every' })
    await user.click(screen.getByTestId('inspector-run-on'))
    await user.click(await screen.findByRole('option', { name: 'Changes the panel rule selects' }))
    expect(node()).toMatchObject({ run_on: 'panel' })
    await user.click(screen.getByTestId('inspector-run-on'))
    await user.click(await screen.findByRole('option', { name: 'Default (panel rule)' }))
    expect(node()).toMatchObject({ run_on: null })
  })

  it('names what the default is for a reviewer that is not on the panel rule (#775)', async () => {
    setupAgent('n_code', 'agent-docs.md')
    expect(await screen.findByTestId('inspector-run-on')).toHaveTextContent('Default (every change)')
  })

  it('hides "Run on" on a coder node (#739)', async () => {
    setupAgent('n_code', 'agent-coder.md')
    await screen.findByTestId('inspector-agent-select')
    expect(screen.queryByTestId('inspector-run-on')).not.toBeInTheDocument()
  })

  it('hides the switch on coder and planner nodes', async () => {
    setupAgent('n_code', 'agent-coder.md')
    await screen.findByTestId('inspector-agent-select')
    expect(screen.queryByTestId('inspector-allow-curl')).not.toBeInTheDocument()
  })

  it('hides the switch on a planner node', async () => {
    setupAgent('n_plan', 'agent-planner.md')
    await screen.findByTestId('planner-help')
    expect(screen.queryByTestId('inspector-allow-curl')).not.toBeInTheDocument()
  })

  it('is disabled in the read-only view', async () => {
    setupAgent('n_code', 'agent-reviewer.md', true)
    expect(await screen.findByTestId('inspector-allow-curl')).toHaveAttribute('aria-disabled', 'true')
  })
})

describe('inspector: Prod verify node (After merge)', () => {
  function setupProd() {
    const graph = phase5Graph()
    graph.nodes.push({ id: 'n_pv', type: 'prod_verify', name: 'Prod verify', position: { x: 900, y: 600 }, suites: [], wait_s: 0, on_failure: null })
    const store = createEditorStore(graph)
    store.getState().selectNode('n_pv')
    renderApp(
      <EditorStoreContext.Provider value={store}>
        <ReactFlowProvider><InspectorBody /></ReactFlowProvider>
      </EditorStoreContext.Provider>,
      { path: '/r/widgets/workflows/dev', route: '/r/:repo/workflows/:id' },
    )
    return { store, node: () => store.getState().graph.nodes.find((n) => n.id === 'n_pv') as Extract<WorkflowNode, { type: 'prod_verify' }> }
  }

  it('explains the node, lists every suite checked and has no connections section', async () => {
    setupProd()
    expect(await screen.findByTestId('prod-verify-help')).toHaveTextContent(/deploys the merged commit/)
    for (const s of ['api', 'flows', 'ticket']) expect(screen.getByTestId(`inspector-suite-${s}`)).toBeChecked()
    expect(screen.getByTestId('inspector-failure-policy')).toBeDisabled()
    expect(screen.queryByRole('region', { name: /connections/i })).not.toBeInTheDocument()
  })

  it('unchecking a suite keeps the rest, checking them all again means "all" (empty list)', async () => {
    const { node } = setupProd()
    const user = userEvent.setup()
    await user.click(await screen.findByTestId('inspector-suite-flows'))
    expect(node().suites).toEqual(['api', 'ticket'])
    expect(screen.getByTestId('inspector-suite-flows')).not.toBeChecked()
    await user.click(screen.getByTestId('inspector-suite-flows'))
    expect(node().suites).toEqual([])
  })

  it('edits the extra wait and keeps it within 0..3600', async () => {
    const { node } = setupProd()
    const user = userEvent.setup()
    const wait = await screen.findByTestId('inspector-wait-s')
    await user.clear(wait)
    await user.type(wait, '45')
    expect(node().wait_s).toBe(45)
    await user.clear(wait)
    await user.type(wait, '99999')
    expect(node().wait_s).toBe(3600)
  })
})

describe('inspector: join review loop switch', () => {
  it('is on by default, shows its help line and toggles lean_review_rounds', async () => {
    const user = userEvent.setup()
    const store = createEditorStore(phase5Graph())
    const id = store.getState().addNode('join', { x: 0, y: 0 }, { select: true })
    store.getState().selectNode(id)
    renderApp(
      <EditorStoreContext.Provider value={store}>
        <ViewContext.Provider value={{ readOnly: false, version: null, diff: null, compare: { baseVersion: null, on: false, loading: false, toggle: () => {} } }}>
          <ReactFlowProvider><InspectorBody /></ReactFlowProvider>
        </ViewContext.Provider>
      </EditorStoreContext.Provider>,
      { path: '/r/widgets/workflows/dev', route: '/r/:repo/workflows/:id' },
    )
    const sw = await screen.findByRole('switch', { name: /Keep approvals, one fix round/ })
    expect(sw).toBeChecked()
    expect(screen.getByText(/open should-fix items are listed on the PR/)).toBeInTheDocument()
    await user.click(screen.getByText('Keep approvals, one fix round'))
    expect(store.getState().graph.nodes.find((n) => n.id === id)).toMatchObject({ lean_review_rounds: false })
    await user.click(screen.getByTestId('inspector-lean-review-rounds'))
    expect(store.getState().graph.nodes.find((n) => n.id === id)).toMatchObject({ lean_review_rounds: true })
  })

  it('has a second switch, on by default (also for a stored node without the key), that toggles check_blocking_findings', async () => {
    const user = userEvent.setup()
    const store = createEditorStore(phase5Graph())
    const id = store.getState().addNode('join', { x: 0, y: 0 }, { select: true })
    store.getState().selectNode(id)
    renderApp(
      <EditorStoreContext.Provider value={store}>
        <ViewContext.Provider value={{ readOnly: false, version: null, diff: null, compare: { baseVersion: null, on: false, loading: false, toggle: () => {} } }}>
          <ReactFlowProvider><InspectorBody /></ReactFlowProvider>
        </ViewContext.Provider>
      </EditorStoreContext.Provider>,
      { path: '/r/widgets/workflows/dev', route: '/r/:repo/workflows/:id' },
    )
    const sw = await screen.findByRole('switch', { name: /Check blocking findings before a fix round/ })
    expect(sw).toBeChecked()
    await user.click(screen.getByText('Check blocking findings before a fix round'))
    expect(store.getState().graph.nodes.find((n) => n.id === id)).toMatchObject({ check_blocking_findings: false })
    await user.click(screen.getByTestId('inspector-check-findings'))
    expect(store.getState().graph.nodes.find((n) => n.id === id)).toMatchObject({ check_blocking_findings: true })
  })
})
