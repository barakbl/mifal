import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ReactFlowProvider } from '@xyflow/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { AUTONOMOUS_TOGGLE } from '../lib/autonomous'
import { EditorStoreContext, ViewContext } from '../lib/context'
import { phase5Graph, sampleAgents } from '../model/fixtures'
import { createEditorStore } from '../model/store'
import { InspectorBody } from './Inspector'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), listAgents: vi.fn(), listChecks: vi.fn(), getAgent: vi.fn(), getFeatures: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const features = (state: 'on' | 'off') => ({
  toggles: [{ name: AUTONOMOUS_TOGGLE, description: '', state, ticket: null, pr: null, created_at: '', changed_at: '', changed_by: '', declared: true, cleanup: false }],
  new: [],
})

/** The toggles were read and the answer reached the components: what is not shown now is really hidden. */
async function togglesLoaded() {
  await waitFor(() => expect(m.getFeatures).toHaveBeenCalled())
  await m.getFeatures.mock.results[0].value
  await act(async () => {})
}

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver
  Element.prototype.scrollIntoView ??= () => {}
  m.listRepos.mockResolvedValue(makeList([makeRepo()]))
  m.listAgents.mockResolvedValue([])
  m.listChecks.mockResolvedValue([])
  m.getAgent.mockResolvedValue({ file: 'agent-ui.md', name: 'UI', description: '', model: null, role: 'reviewer', content: '# UI' })
  m.getFeatures.mockResolvedValue(features('on'))
})

function setup(nodeId: string, patch: Record<string, unknown> = {}, readOnly = false) {
  const store = createEditorStore(phase5Graph())
  store.getState().setAgents([...sampleAgents, { file: 'agent-ui.md', role: 'reviewer' }] as typeof sampleAgents)
  if (Object.keys(patch).length) store.getState().updateNode(nodeId, patch)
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

describe('inspector: "In autonomous umbrellas" (#1526)', () => {
  it('names the default of a UI reviewer, sets "In each ticket" and clears it again', async () => {
    const user = userEvent.setup()
    const { node } = setup('n_code', { agent: 'agent-ui.md' })
    const field = await screen.findByTestId('inspector-in-autonomous')
    expect(field).toHaveTextContent('Default (at the gate)')
    expect(screen.getByText('In autonomous umbrellas')).toBeInTheDocument()
    expect(screen.getByText('At the gate: skipped in the tickets, runs once at the end.')).toBeInTheDocument()
    await user.click(field)
    await user.click(await screen.findByRole('option', { name: 'In each ticket' }))
    expect(node()).toMatchObject({ in_autonomous: 'ticket' })
    await user.click(screen.getByTestId('inspector-in-autonomous'))
    await user.click(await screen.findByRole('option', { name: 'Default (at the gate)' }))
    expect(node()).toMatchObject({ in_autonomous: null })
  })

  it('names "in each ticket" as the default of a Code reviewer and sets "At the gate"', async () => {
    const user = userEvent.setup()
    const { node } = setup('n_code', { agent: 'agent-reviewer.md' })
    const field = await screen.findByTestId('inspector-in-autonomous')
    expect(field).toHaveTextContent('Default (in each ticket)')
    await user.click(field)
    await user.click(await screen.findByRole('option', { name: 'At the gate' }))
    expect(node()).toMatchObject({ in_autonomous: 'gate' })
  })

  it('is on a check: the test step runs in each ticket, the CI step waits for the gate', async () => {
    const user = userEvent.setup()
    const { node } = setup('n_tests', { check_kind: 'test' })
    expect(await screen.findByTestId('inspector-in-autonomous')).toHaveTextContent('Default (in each ticket)')
    await user.click(screen.getByTestId('inspector-in-autonomous'))
    await user.click(await screen.findByRole('option', { name: 'At the gate' }))
    expect(node()).toMatchObject({ in_autonomous: 'gate' })
  })

  it('is on the CI check too', async () => {
    setup('n_tests', { check_kind: 'ci' })
    expect(await screen.findByTestId('inspector-in-autonomous')).toHaveTextContent('Default (at the gate)')
  })

  it('is hidden on a Coder, and while the toggle is off', async () => {
    setup('n_code', { agent: 'agent-coder.md' })
    await screen.findByTestId('inspector-agent-select')
    expect(screen.queryByTestId('inspector-in-autonomous')).not.toBeInTheDocument()
  })

  it('is hidden on a reviewer while the toggle is off', async () => {
    m.getFeatures.mockResolvedValue(features('off'))
    setup('n_code', { agent: 'agent-ui.md' })
    await screen.findByTestId('inspector-run-on')
    await togglesLoaded()
    expect(screen.queryByTestId('inspector-in-autonomous')).not.toBeInTheDocument()
    expect(screen.queryByText('In autonomous umbrellas')).not.toBeInTheDocument()
  })

  it('is disabled in a published version', async () => {
    setup('n_code', { agent: 'agent-ui.md' }, true)
    expect(await screen.findByTestId('inspector-in-autonomous')).toBeDisabled()
  })
})
