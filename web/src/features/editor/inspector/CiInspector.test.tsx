import { act, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ReactFlowProvider } from '@xyflow/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { CheckStepInfo } from '@/features/runs/CheckInfo'
import { buildSteps } from '@/features/runs/fixtures'
import { Palette } from '../panels/Palette'
import { EditorStoreContext } from '../lib/context'
import { phase5Graph } from '../model/fixtures'
import { createEditorStore } from '../model/store'
import { InspectorBody } from './Inspector'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), listAgents: vi.fn(), listChecks: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue(makeList([makeRepo()]))
  m.listAgents.mockResolvedValue([])
  m.listChecks.mockResolvedValue([])
})

function withCi() {
  const graph = phase5Graph()
  graph.nodes.push({ id: 'n_ci', type: 'check', name: 'GitHub CI', position: { x: 0, y: 0 }, check_id: null, check_kind: 'ci' })
  return createEditorStore(graph)
}

function renderWith(store: ReturnType<typeof createEditorStore>, ui: React.ReactNode) {
  renderApp(
    <EditorStoreContext.Provider value={store}><ReactFlowProvider>{ui}</ReactFlowProvider></EditorStoreContext.Provider>,
    { path: '/r/widgets/workflows/dev', route: '/r/:repo/workflows/:id' },
  )
}

describe('GitHub CI node in the editor', () => {
  it('shows its two settings and writes them to the node', async () => {
    const user = userEvent.setup()
    const store = withCi()
    store.getState().selectNode('n_ci')
    renderWith(store, <InspectorBody />)
    expect(await screen.findByTestId('ci-note')).toHaveTextContent(/waits for the repo’s GitHub checks/)
    expect(screen.getByRole('switch', { name: /Re-run flaky failures once/ })).toBeChecked()
    const wait = screen.getByTestId('inspector-ci-wait')
    await user.type(wait, '45')
    const node = () => store.getState().graph.nodes.find((n) => n.id === 'n_ci')!
    expect(node()).toMatchObject({ wait_max_min: 45 })
    await user.click(screen.getByRole('switch', { name: /Re-run flaky failures once/ }))
    expect(node()).toMatchObject({ rerun_flaky: false })
    await user.clear(wait)
    expect(node()).toMatchObject({ wait_max_min: null })
  })

  it('toggles the flaky switch from its label text (#775)', async () => {
    const user = userEvent.setup()
    const store = withCi()
    store.getState().selectNode('n_ci')
    renderWith(store, <InspectorBody />)
    await user.click(await screen.findByText('Re-run flaky failures once'))
    expect(store.getState().graph.nodes.find((n) => n.id === 'n_ci')).toMatchObject({ rerun_flaky: false })
  })

  it('does not rewrite the wait while typing, and clamps on blur (#775)', async () => {
    const user = userEvent.setup()
    const store = withCi()
    store.getState().selectNode('n_ci')
    renderWith(store, <InspectorBody />)
    expect(await screen.findByText(/1 to 240/)).toBeInTheDocument()
    const wait = screen.getByTestId('inspector-ci-wait')
    const node = () => store.getState().graph.nodes.find((n) => n.id === 'n_ci')!
    await user.type(wait, '0')
    expect(wait).toHaveValue(0)
    await user.tab()
    expect(wait).toHaveValue(1)
    expect(node()).toMatchObject({ wait_max_min: 1 })
    await user.clear(wait)
    await user.type(wait, '999')
    await user.tab()
    expect(wait).toHaveValue(240)
    expect(node()).toMatchObject({ wait_max_min: 240 })
  })

  it('shows an outside change of the wait (undo/redo) while the field is not focused', async () => {
    const store = withCi()
    store.getState().selectNode('n_ci')
    renderWith(store, <InspectorBody />)
    const wait = await screen.findByTestId('inspector-ci-wait')
    act(() => store.getState().updateNode('n_ci', { wait_max_min: 30 } as never))
    expect(wait).toHaveValue(30)
    act(() => store.getState().updateNode('n_ci', { wait_max_min: null } as never))
    expect(wait).toHaveValue(null)
  })

  it('has a palette entry that adds a check node of kind ci', async () => {
    const user = userEvent.setup()
    const store = createEditorStore(phase5Graph())
    renderWith(store, <Palette />)
    const before = store.getState().graph.nodes.length
    await user.click(await screen.findByTestId('palette-item-ci'))
    const added = store.getState().graph.nodes.at(-1)!
    expect(store.getState().graph.nodes).toHaveLength(before + 1)
    expect(added).toMatchObject({ type: 'check', check_kind: 'ci', name: 'GitHub CI' })
  })
})

describe('GitHub CI step on the run page', () => {
  const ci = (extra: Record<string, unknown>) => ({ ...buildSteps()[0], node_type: 'check', check_kind: 'ci', node_name: 'GitHub CI', ...extra }) as never

  it('shows the waiting state with the checks done', () => {
    renderApp(<CheckStepInfo step={ci({ status: 'running', ci_checks: [3, 8] })} base="main" />, { path: '/', route: '/' })
    expect(screen.getByTestId('ci-waiting')).toHaveTextContent('Waiting for CI, 3 of 8')
  })

  it('shows the re-run and the known flaky tests', () => {
    renderApp(<CheckStepInfo step={ci({ status: 'succeeded', ci_reran: true, ci_flaky: ['tests/a.py::test_x'] })} base="main" />, { path: '/', route: '/' })
    expect(screen.getByTestId('ci-reran')).toHaveTextContent('Re-ran the failed jobs')
    expect(screen.getByTestId('ci-flaky')).toHaveTextContent('tests/a.py::test_x')
    expect(screen.queryByTestId('ci-waiting')).toBeNull()
  })
})
