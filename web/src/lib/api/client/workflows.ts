import type {
  AgentDetail,
  AgentSummary,
  Autonomy,
  AutonomySettings,
  CheckDetail,
  CheckSummary,
  CreateWorkflowRequest,
  CreateWorkflowTypeRequest,
  PublishRequest,
  SetActiveVersionRequest,
  UpdateWorkflowRequest,
  UpdateWorkflowTypeRequest,
  WorkflowChatRequest,
  WorkflowChatResponse,
  WorkflowDetail,
  WorkflowGraph,
  WorkflowSummary,
  WorkflowTemplateInfo,
  WorkflowType,
  WorkflowVersion,
} from '../types'
import { enc, r, req } from './http'

export const workflowsApi = {
  listWorkflowTypes: () => req<WorkflowType[]>('GET', '/api/workflow-types'),
  /** phase 5: templates of one type (or all), from seeds/templates/<type>/*.yaml */
  listWorkflowTemplates: (type?: string) =>
    req<WorkflowTemplateInfo[]>('GET', type ? `/api/workflow-templates?type=${enc(type)}` : '/api/workflow-templates'),
  createWorkflowType: (body: CreateWorkflowTypeRequest) => req<WorkflowType>('POST', '/api/workflow-types', body),
  updateWorkflowType: (id: string, body: UpdateWorkflowTypeRequest) =>
    req<WorkflowType>('PATCH', `/api/workflow-types/${enc(id)}`, body),
  /** 409 {reason: 'type_in_use', used_by: TypeUsage[]} */
  deleteWorkflowType: (id: string) => req<void>('DELETE', `/api/workflow-types/${enc(id)}`),

  listWorkflows: (repo: string) => req<WorkflowSummary[]>('GET', r(repo, '/workflows')),
  getWorkflow: (repo: string, id: string) => req<WorkflowDetail>('GET', r(repo, `/workflows/${enc(id)}`)),
  createWorkflow: (repo: string, body: CreateWorkflowRequest) => req<WorkflowDetail>('POST', r(repo, '/workflows'), body),
  updateWorkflow: (repo: string, id: string, body: UpdateWorkflowRequest) =>
    req<WorkflowDetail>('PATCH', r(repo, `/workflows/${enc(id)}`), body),
  /** 409 reason workflow_active | workflow_claimed */
  deleteWorkflow: (repo: string, id: string) => req<void>('DELETE', r(repo, `/workflows/${enc(id)}`)),
  getWorkflowVersion: (repo: string, id: string, n: number) =>
    req<WorkflowVersion>('GET', r(repo, `/workflows/${enc(id)}/versions/${n}`)),
  /** 422 ActivationError when `activate` and the graph is invalid (nothing written) */
  publishWorkflow: (repo: string, id: string, body: PublishRequest) =>
    req<WorkflowDetail>('POST', r(repo, `/workflows/${enc(id)}/versions`), body),
  restoreWorkflowVersion: (repo: string, id: string, n: number) =>
    req<WorkflowDetail>('POST', r(repo, `/workflows/${enc(id)}/versions/${n}/restore`)),
  /** version null = deactivate (drain); 422 ActivationError */
  setActiveVersion: (repo: string, id: string, body: SetActiveVersionRequest) =>
    req<WorkflowDetail>('PUT', r(repo, `/workflows/${enc(id)}/active`), body),
  saveWorkflowDraft: (repo: string, id: string, graph: WorkflowGraph) =>
    req<{ draft_updated_at: string }>('PUT', r(repo, `/workflows/${enc(id)}/draft`), graph),
  discardWorkflowDraft: (repo: string, id: string) => req<void>('DELETE', r(repo, `/workflows/${enc(id)}/draft`)),
  listAgents: (repo: string) => req<AgentSummary[]>('GET', r(repo, '/agents')),
  getAgent: (repo: string, file: string) => req<AgentDetail>('GET', r(repo, `/agents/${enc(file)}`)),
  listChecks: (repo: string) => req<CheckSummary[]>('GET', r(repo, '/checks')),
  getCheck: (repo: string, id: number) => req<CheckDetail>('GET', r(repo, `/checks/${id}`)),

  workflowChat: (repo: string, id: string, body: WorkflowChatRequest) =>
    req<WorkflowChatResponse>('POST', r(repo, `/workflows/${enc(id)}/chat`), body),
  /** #622: the board's default autonomy level */
  getAutonomy: (repo: string, workflow: string) => req<AutonomySettings>('GET', r(repo, `/workflows/${workflow}/autonomy`)),
  setAutonomy: (repo: string, workflow: string, level: Autonomy) =>
    req<AutonomySettings>('PUT', r(repo, `/workflows/${workflow}/autonomy`), { level }),
}

/** Query keys; every repo-scoped key starts with `['repo', repo]` (see `./index.ts`). */
export const workflowsKeys = {
  workflowTypes: ['workflow-types'] as const,
  /** phase 5 */
  workflowTemplates: (type?: string) => ['workflow-templates', type ?? '*'] as const,
  // phase 4: workflows
  workflows: (repo: string) => ['repo', repo, 'workflows'] as const,
  /** prefix of everything about one workflow (detail, versions, board) */
  workflow: (repo: string, id: string) => ['repo', repo, 'workflow', id] as const,
  workflowVersion: (repo: string, id: string, n: number) => ['repo', repo, 'workflow', id, 'version', n] as const,
  autonomy: (repo: string, id: string) => ['repo', repo, 'workflow', id, 'autonomy'] as const,
  agents: (repo: string) => ['repo', repo, 'agents'] as const,
  agent: (repo: string, file: string) => ['repo', repo, 'agent', file] as const,
  checks: (repo: string) => ['repo', repo, 'checks'] as const,
  check: (repo: string, id: number) => ['repo', repo, 'check', id] as const,
}
