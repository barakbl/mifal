import { act, screen, waitFor } from '@testing-library/react'
import { ReactFlowProvider, type NodeProps } from '@xyflow/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { WorkflowNode } from '@/lib/api/types'
import { AUTONOMOUS_TOGGLE } from '../lib/autonomous'
import { EditorStoreContext, ViewContext } from '../lib/context'
import { phase5Graph, sampleAgents } from '../model/fixtures'
import type { FlowNode } from '../model/mapping'
import { createEditorStore } from '../model/store'
import { WorkflowNodeCard } from './WorkflowNodeCard'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), listAgents: vi.fn(), listChecks: vi.fn(), getFeatures: vi.fn() } }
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
  m.listRepos.mockResolvedValue(makeList([makeRepo()]))
  m.listAgents.mockResolvedValue([])
  m.listChecks.mockResolvedValue([])
  m.getFeatures.mockResolvedValue(features('on'))
})

function card(node: WorkflowNode) {
  const store = createEditorStore(phase5Graph())
  store.getState().setAgents([...sampleAgents, { file: 'agent-ui.md', role: 'reviewer' }] as typeof sampleAgents)
  const props = { id: node.id, selected: false, data: { node, severity: null, issues: [], usedOutcomes: [], diff: undefined } } as unknown as NodeProps<FlowNode>
  renderApp(
    <EditorStoreContext.Provider value={store}>
      <ViewContext.Provider value={{ readOnly: false, version: null, diff: null, compare: { baseVersion: null, on: false, loading: false, toggle: () => {} } }}>
        <ReactFlowProvider><WorkflowNodeCard {...props} /></ReactFlowProvider>
      </ViewContext.Provider>
    </EditorStoreContext.Provider>,
    { path: '/r/widgets/workflows/dev', route: '/r/:repo/workflows/:id' },
  )
}

const base = { position: { x: 0, y: 0 } }
const ui = { id: 'n_ui', type: 'agent', name: 'UI review', agent: 'agent-ui.md', model: null, ...base } as WorkflowNode
const code = { id: 'n_rev', type: 'agent', name: 'Code review', agent: 'agent-reviewer.md', model: null, ...base } as WorkflowNode
const ci = { id: 'n_ci', type: 'check', name: 'CI', check_id: null, check_kind: 'ci', ...base } as WorkflowNode

describe('node card: the "At the gate" label (#1526)', () => {
  it('shows on a step that waits for the gate', async () => {
    card(ui)
    expect(await screen.findByTestId('at-the-gate')).toHaveTextContent('At the gate')
    expect(screen.getByTestId('node-n_ui')).toBeInTheDocument()
  })

  it('shows on the CI check', async () => {
    card(ci)
    expect(await screen.findByTestId('at-the-gate')).toBeInTheDocument()
  })

  it('is not shown on a step that runs in each ticket', async () => {
    card(code)
    await togglesLoaded()
    await screen.findByTestId('node-n_rev')
    expect(screen.queryByTestId('at-the-gate')).not.toBeInTheDocument()
  })

  it('follows the setting of the step', async () => {
    card({ ...code, in_autonomous: 'gate' } as WorkflowNode)
    expect(await screen.findByTestId('at-the-gate')).toBeInTheDocument()
  })

  it('is hidden while the toggle is off', async () => {
    m.getFeatures.mockResolvedValue(features('off'))
    card(ui)
    await togglesLoaded()
    await screen.findByTestId('node-n_ui')
    expect(screen.queryByTestId('at-the-gate')).not.toBeInTheDocument()
  })
})
