import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ThemeProvider } from '@/app/theme'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ActivationIssuesDialog, DeactivateDialog, drainEffects } from './activation'
import { ImportWorkflowDialog } from './ImportWorkflowDialog'
import { NewWorkflowDialog, useNewWorkflowDialog, validateId } from './NewWorkflowDialog'
import WorkflowsPage from './WorkflowsPage'
import { relativeTime } from './format'
import { TYPES, wf } from './testData'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import { slugify } from './hooks'
import type { WorkflowTemplateInfo } from '@/lib/api/types'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      listWorkflows: vi.fn(), listWorkflowTypes: vi.fn(), createWorkflow: vi.fn(), createWorkflowType: vi.fn(), deleteWorkflow: vi.fn(),
      setActiveVersion: vi.fn(), listWorkflowTemplates: vi.fn(), listRepos: vi.fn(), getWorkflow: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const tpl = (id: string, name: string, order: number): WorkflowTemplateInfo => ({
  type: 'dev', id, name, description: `${name} flow`, order, node_count: 2,
  graph: {
    schema_version: 1,
    nodes: [
      { id: 's', type: 'start', name: 'Start', position: { x: 0, y: 0 }, trigger_label: 'go' },
      { id: 'e', type: 'end', name: 'End', position: { x: 200, y: 0 }, final_label: null },
    ],
    edges: [{ id: 'x', source: 's', target: 'e', outcome: 'pass', label: null, max_retries: null }],
  } as WorkflowTemplateInfo['graph'],
})

function page() {
  return renderApp(
    <ThemeProvider>
      <WorkflowsPage />
      <NewWorkflowDialog />
      <ImportWorkflowDialog />
      <ActivationIssuesDialog />
      <DeactivateDialog />
    </ThemeProvider>,
    { path: '/r/widgets/workflows', route: '/r/:repo/workflows' },
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  useNewWorkflowDialog.setState({ isOpen: false })
  m.listRepos.mockResolvedValue(makeList([makeRepo(), makeRepo({ id: 'blog', name: 'Blog', position: 1 })]))
  m.listWorkflowTypes.mockResolvedValue(TYPES)
  m.listWorkflowTemplates.mockResolvedValue([tpl('standard', 'Development', 1)])
  m.listWorkflows.mockImplementation(async (repo: string) =>
    repo === 'blog' ? [wf('ship', 2, { name: 'Ship' })] : [
      wf('default', 3, { name: 'Development', counts: { ready: 2, running: 1, done: 4 } }),
      wf('triage', null, { name: 'Triage', type: 'bugs', has_draft: true, issues: [{ severity: 'error', code: 'x', message: 'No End node', node_id: null, edge_id: null }] }),
    ])
})

async function clickWhenInteractive(testId: string) {
  const el = await screen.findByTestId(testId)
  await waitFor(() => expect(getComputedStyle(el).pointerEvents).not.toBe('none'))
  await userEvent.click(el)
}

describe('WorkflowsPage', () => {
  it('renders cards with type, active/inactive badge, latest version, draft dot and issues warning', async () => {
    page()
    const cards = await screen.findAllByTestId('workflow-card')
    expect(cards.map((c) => c.getAttribute('data-id'))).toEqual(['default', 'triage'])
    expect(within(cards[0]).getByTestId('active-badge')).toHaveTextContent('Active v3')
    expect(within(cards[0]).getByTestId('latest-version')).toHaveTextContent('Latest v3')
    expect(within(cards[1]).getByTestId('inactive-badge')).toBeInTheDocument()
    expect(within(cards[1]).getByTestId('draft-dot')).toBeInTheDocument()
    expect(within(cards[1]).getByTestId('issues-badge')).toHaveTextContent('1 activation issue')
  })

  it('filters by type chip', async () => {
    page()
    await screen.findAllByTestId('workflow-card')
    await userEvent.click(screen.getByTestId('type-chip-bugs'))
    expect((await screen.findAllByTestId('workflow-card')).map((c) => c.getAttribute('data-id'))).toEqual(['triage'])
    expect(screen.getByTestId('type-chip-bugs')).toHaveAttribute('aria-pressed', 'true')
  })

  it('activates the latest version of an inactive workflow', async () => {
    m.setActiveVersion.mockResolvedValue({})
    page()
    const card = (await screen.findAllByTestId('workflow-card'))[1]
    await userEvent.click(within(card).getByTestId('card-activate'))
    await waitFor(() => expect(m.setActiveVersion).toHaveBeenCalledWith('widgets', 'triage', { version: 3 }))
  })

  it('a 422 on activate lists the problems', async () => {
    m.setActiveVersion.mockRejectedValue(new HttpError(422, 'invalid', { detail: 'invalid', issues: [{ severity: 'error', code: 'x', message: 'No End node', node_id: null, edge_id: null }] }))
    page()
    await userEvent.click(within((await screen.findAllByTestId('workflow-card'))[1]).getByTestId('card-activate'))
    expect(await screen.findByTestId('activation-issues-dialog')).toHaveTextContent('No End node')
  })

  it('deactivation asks first and lists the drain effects', async () => {
    m.setActiveVersion.mockResolvedValue({})
    page()
    const card = (await screen.findAllByTestId('workflow-card'))[0]
    await userEvent.click(within(card).getByTestId('workflow-card-menu'))
    await userEvent.click(await screen.findByTestId('menu-deactivate'))
    const fx = await screen.findByTestId('deactivate-effects')
    expect(fx).toHaveTextContent('2 queued issues return to the backlog')
    expect(fx).toHaveTextContent('1 running run finishes first')
    expect(fx).toHaveTextContent('4 done or failed issues leave the board')
    expect(m.setActiveVersion).not.toHaveBeenCalled()
    await userEvent.click(screen.getByTestId('deactivate-confirm'))
    await waitFor(() => expect(m.setActiveVersion).toHaveBeenCalledWith('widgets', 'default', { version: null }))
  })

  it('delete is disabled while active and works for an inactive one', async () => {
    m.deleteWorkflow.mockResolvedValue(undefined)
    page()
    const cards = await screen.findAllByTestId('workflow-card')
    await userEvent.click(within(cards[0]).getByTestId('workflow-card-menu'))
    const del = await screen.findByTestId('menu-delete')
    expect(del).toHaveAttribute('aria-disabled', 'true')
    expect(del).toHaveTextContent('Deactivate it first')
    await userEvent.keyboard('{Escape}')
    await userEvent.click(within(cards[1]).getByTestId('workflow-card-menu'))
    await userEvent.click(await screen.findByTestId('menu-delete'))
    await userEvent.click(await screen.findByTestId('confirm-delete'))
    await waitFor(() => expect(m.deleteWorkflow).toHaveBeenCalledWith('widgets', 'triage'))
  })

  it('shows the empty state, and an error state with retry', async () => {
    m.listWorkflows.mockResolvedValueOnce([])
    page()
    expect(await screen.findByTestId('workflows-empty')).toBeInTheDocument()
  })

  it('error state', async () => {
    m.listWorkflows.mockRejectedValue(new Error('boom'))
    page()
    expect(await screen.findByTestId('workflows-error')).toHaveTextContent('boom')
  })
})

describe('NewWorkflowDialog', () => {
  it('slugs the id from the name until it is edited, and creates from the template', async () => {
    m.createWorkflow.mockResolvedValue({ ...wf('bug-triage', null), import_skipped: [] })
    const { router } = page()
    await screen.findAllByTestId('workflow-card')
    await userEvent.click(screen.getByTestId('new-workflow-button'))
    await userEvent.type(await screen.findByTestId('new-workflow-name'), 'Bug Triage!')
    expect(screen.getByTestId('new-workflow-id')).toHaveValue('bug-triage')
    await userEvent.click(screen.getByTestId('new-workflow-submit'))
    expect(await screen.findByText('Describe what this workflow is for.')).toBeInTheDocument()
    await userEvent.type(screen.getByTestId('new-workflow-description'), 'Triage new bugs')
    await userEvent.click(screen.getByTestId('new-workflow-submit'))
    await waitFor(() => expect(m.createWorkflow).toHaveBeenCalledWith('widgets', { id: 'bug-triage', name: 'Bug Triage!', description: 'Triage new bugs', type: 'dev', source: 'template', template: 'standard' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/r/widgets/workflows/bug-triage'))
  })

  it('preselects the only template and shows its card', async () => {
    page()
    await screen.findAllByTestId('workflow-card')
    await userEvent.click(screen.getByTestId('new-workflow-button'))
    const card = await screen.findByTestId('template-standard')
    expect(card).toHaveAttribute('aria-checked', 'true')
    expect(card).toHaveTextContent('Development')
    expect(card).toHaveTextContent('2 nodes')
    expect(within(card).getByTestId('template-thumbnail')).toBeInTheDocument()
  })

  it('chooses among several templates (arrow keys move the radio selection) and sends the id', async () => {
    m.listWorkflowTemplates.mockResolvedValue([tpl('standard', 'Development', 1), tpl('lean', 'Lean', 2), tpl('deep', 'Deep', 3)])
    m.createWorkflow.mockResolvedValue({ ...wf('lean-wf', null), import_skipped: [] })
    page()
    await screen.findAllByTestId('workflow-card')
    await userEvent.click(screen.getByTestId('new-workflow-button'))
    const first = await screen.findByTestId('template-standard')
    expect(first).toHaveAttribute('aria-checked', 'true')
    first.focus()
    await userEvent.keyboard('{ArrowRight}')
    expect(screen.getByTestId('template-lean')).toHaveAttribute('aria-checked', 'true')
    expect(screen.getByTestId('template-lean')).toHaveFocus()
    await userEvent.keyboard('{ArrowLeft}{ArrowLeft}')
    expect(screen.getByTestId('template-deep')).toHaveAttribute('aria-checked', 'true')
    await userEvent.click(screen.getByTestId('template-lean'))
    await userEvent.type(screen.getByTestId('new-workflow-name'), 'Lean wf')
    await userEvent.type(screen.getByTestId('new-workflow-description'), 'Lean')
    await userEvent.click(screen.getByTestId('new-workflow-submit'))
    await waitFor(() => expect(m.createWorkflow).toHaveBeenCalledWith('widgets', expect.objectContaining({ source: 'template', template: 'lean' })))
  })

  it('shows an unknown_template error inline', async () => {
    m.createWorkflow.mockRejectedValue(new HttpError(422, 'Unprocessable', { detail: { reason: 'unknown_template' } }))
    page()
    await screen.findAllByTestId('workflow-card')
    await userEvent.click(screen.getByTestId('new-workflow-button'))
    await screen.findByTestId('template-standard')
    await userEvent.type(screen.getByTestId('new-workflow-name'), 'Gone')
    await userEvent.type(screen.getByTestId('new-workflow-description'), 'x')
    await userEvent.click(screen.getByTestId('new-workflow-submit'))
    expect(await screen.findByTestId('template-error')).toHaveTextContent('no longer exists')
  })

  it('creates a new type inline and selects it (no template: starts empty)', async () => {
    const qa = { id: 'qa', name: 'QA', icon: 'flask-conical', color: 'green', builtin: false, has_template: false, template_count: 0 }
    m.createWorkflowType.mockImplementation(async () => { m.listWorkflowTypes.mockResolvedValue([...TYPES, qa]); return qa })
    m.createWorkflow.mockResolvedValue({ ...wf('qa-run', null), import_skipped: [] })
    page()
    await screen.findAllByTestId('workflow-card')
    await userEvent.click(screen.getByTestId('new-workflow-button'))
    await userEvent.click(await screen.findByTestId('new-workflow-type'))
    await clickWhenInteractive('type-option-new')
    await userEvent.type(await screen.findByTestId('new-type-name'), 'QA')
    await userEvent.click(screen.getByTestId('type-icon-flask-conical'))
    await userEvent.click(screen.getByTestId('type-color-green'))
    await userEvent.click(screen.getByTestId('new-type-create'))
    await waitFor(() => expect(m.createWorkflowType).toHaveBeenCalledWith({ name: 'QA', icon: 'flask-conical', color: 'green' }))
    await waitFor(() => expect(screen.queryByTestId('new-type-form')).not.toBeInTheDocument())
    expect(screen.queryByTestId('new-workflow-source-template')).not.toBeInTheDocument()
    await userEvent.type(screen.getByTestId('new-workflow-name'), 'QA run')
    await userEvent.type(screen.getByTestId('new-workflow-description'), 'Runs QA')
    await userEvent.click(screen.getByTestId('new-workflow-submit'))
    await waitFor(() => expect(m.createWorkflow).toHaveBeenCalledWith('widgets', expect.objectContaining({ type: 'qa', source: 'empty', id: 'qa-run' })))
  })

  it('a type without templates starts empty and hides the template option', async () => {
    m.listWorkflowTemplates.mockResolvedValue([])
    page()
    await screen.findAllByTestId('workflow-card')
    await userEvent.click(screen.getByTestId('new-workflow-button'))
    await userEvent.click(await screen.findByTestId('new-workflow-type'))
    await clickWhenInteractive('type-option-bugs')
    expect(await screen.findByTestId('no-templates')).toHaveTextContent('No templates for this type yet')
    expect(screen.getByTestId('new-workflow-source-empty')).toHaveAttribute('aria-checked', 'true')
    expect(screen.queryByTestId('template-list')).not.toBeInTheDocument()
  })

  it('rejects an id that already exists', async () => {
    page()
    await screen.findAllByTestId('workflow-card')
    await userEvent.click(screen.getByTestId('new-workflow-button'))
    await userEvent.type(await screen.findByTestId('new-workflow-name'), 'Default')
    expect(await screen.findByText(/already exists/)).toBeInTheDocument()
  })

  it('validateId / slugify', () => {
    expect(validateId('Bad Id', [])).toMatch(/lowercase/)
    expect(validateId('ok', ['ok'])).toMatch(/exists/)
    expect(validateId('ok-1', [])).toBeNull()
    expect(slugify('  Hello, World -- 2 ')).toBe('hello-world-2')
  })
})

describe('ImportWorkflowDialog', () => {
  it('imports the latest version of the first workflow of another repo and opens the editor', async () => {
    m.getWorkflow.mockResolvedValue({ ...wf('ship', 2), versions: [{ version: 1, created_at: '', note: null, node_count: 3 }, { version: 2, created_at: '', note: 'tuned', node_count: 3 }] })
    m.createWorkflow.mockResolvedValue({ ...wf('ship', null), import_skipped: ['agents/planner.md'] })
    const { router } = page()
    await screen.findAllByTestId('workflow-card')
    await userEvent.click(screen.getByTestId('workflows-menu'))
    await userEvent.click(await screen.findByTestId('import-workflow-menu-item'))
    await waitFor(() => expect(screen.getByTestId('import-name')).toHaveValue('Ship'))
    expect(await screen.findByTestId('import-version')).toHaveTextContent('Latest (v3)')
    await userEvent.click(screen.getByTestId('import-submit'))
    await waitFor(() => expect(m.createWorkflow).toHaveBeenCalledWith('widgets', expect.objectContaining({ source: 'import', id: 'ship', from_repo: 'blog', from_workflow: 'ship', from_version: null })))
    await waitFor(() => expect(router.state.location.pathname).toBe('/r/widgets/workflows/ship'))
  })
})

describe('helpers', () => {
  it('drainEffects words the counts', () => {
    expect(drainEffects(wf('a', 1).counts)).toEqual([])
    expect(drainEffects(wf('a', 1, { counts: { ready: 1, running: 2, failed: 1 } }).counts)).toEqual([
      '1 queued issue return to the backlog', '2 running runs finish first', '1 done or failed issue leave the board (their run history stays)',
    ])
  })
  it('relativeTime', () => {
    expect(relativeTime(new Date().toISOString())).toBe('just now')
  })
})
