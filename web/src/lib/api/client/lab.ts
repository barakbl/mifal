import type { LabDecided, LabDecision, LabExperimentDetail, LabList, LabTicketPlans } from '../types'
import { r, req } from './http'

export const labApi = {
  /** The Lab's experiments, newest first, with the count over all of them (404 `feature_off` while the toggle is off). */
  getLabExperiments: (repo: string) => req<LabList>('GET', r(repo, '/lab/experiments')),
  /** One experiment with its plan, estimate, sides and, for a draft, what it lacks. */
  getLabExperiment: (repo: string, id: number) => req<LabExperimentDetail>('GET', r(repo, `/lab/experiments/${id}`)),
  /** A new draft; it spends nothing (docs/api/1385-lab-experiments, 1423-lab-self-check-fields). A 422 names what is refused. */
  createLabExperiment: (repo: string, body: Record<string, unknown>) => req<LabExperimentDetail>('POST', r(repo, '/lab/experiments'), body),
  /** Change a draft: the fields given. A 409 says the experiment is not a draft any more. */
  editLabExperiment: (repo: string, id: number, body: Record<string, unknown>) => req<LabExperimentDetail>('PATCH', r(repo, `/lab/experiments/${id}`), body),
  /** A complete draft waits for the owner's approval (a 422 names what is missing). Spends nothing. */
  submitLabExperiment: (repo: string, id: number) => req<LabExperimentDetail>('POST', r(repo, `/lab/experiments/${id}/submit`)),
  /** Locks the plan and lets the experiment spend up to its budget. The default does not skip the wait for tickets. */
  /** Stops a running, paused or waiting experiment for good. The reason is kept with it; an empty one is refused (422). */
  stopLabExperiment: (repo: string, id: number, reason: string) => req<LabExperimentDetail>('POST', r(repo, `/lab/experiments/${id}/stop`), { reason }),
  /** A new draft with the same plan and the next version; the experiment itself stays as it was. Spends nothing. */
  newVersionLabExperiment: (repo: string, id: number) => req<LabExperimentDetail>('POST', r(repo, `/lab/experiments/${id}/new-version`)),
  approveLabExperiment: (repo: string, id: number) => req<LabExperimentDetail>('POST', r(repo, `/lab/experiments/${id}/approve`)),
  /** Write down the decision on a counted experiment, once (docs/api/1422-lab-decision-tickets). The note is optional. A 409 says it moved on. */
  decideLabExperiment: (repo: string, id: number, body: { decision: LabDecision; note: string }) =>
    req<LabDecided>('POST', r(repo, `/lab/experiments/${id}/decide`), body),
  /** Both plans of one ticket; only after the experiment has ended (409 before). */
  getLabTicketPlans: (repo: string, id: number, ticket: number) => req<LabTicketPlans>('GET', r(repo, `/lab/experiments/${id}/tickets/${ticket}`)),
}

export const labKeys = {
  labExperiments: (repo: string) => ['repo', repo, 'lab', 'experiments'] as const,
  labExperiment: (repo: string, id: number) => ['repo', repo, 'lab', 'experiment', id] as const,
  labTicketPlans: (repo: string, id: number, ticket: number) => ['repo', repo, 'lab', 'ticket-plans', id, ticket] as const,
}
