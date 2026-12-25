import type { LabAsk, LabBlocks, LabDecided, LabDecision, LabExperimentDetail, LabList, LabTicketPlans } from '../types'
import { HttpError, r, req } from './http'

export const labApi = {
  /** The Lab's experiments, newest first, with the count over all of them (404 `feature_off` while the toggle is off). */
  getLabExperiments: (repo: string) => req<LabList>('GET', r(repo, '/lab/experiments')),
  /** The catalog of what can be replayed, changed and counted (docs/api/1460-lab-blocks); the wizard reads its choices here. */
  getLabBlocks: (repo: string) => req<LabBlocks>('GET', r(repo, '/lab/blocks')),
  /** #1462: ask in plain words (docs/api/1462-lab-ask). Answers 202 with the id of the question; it spends up to $0.50 that counts in no budget. */
  askLab: (repo: string, question: string) => req<LabAsk>('POST', r(repo, '/lab/ask'), { question }),
  /** One question: running, then done, failed or cancelled. A 404 means mifal was restarted and forgot it. */
  getLabAsk: (repo: string, id: string) => req<LabAsk>('GET', r(repo, `/lab/ask/${encodeURIComponent(id)}`)),
  /** Stop a running question now; part of its cost may be spent already. */
  cancelLabAsk: (repo: string, id: string) => req<LabAsk>('POST', r(repo, `/lab/ask/${encodeURIComponent(id)}/cancel`)),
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
  /** The page of one experiment as an A4 PDF, made by the server (docs/api/1446-lab-pdf). The server's words come back in the error. */
  labExperimentPdf: async (repo: string, id: number): Promise<{ blob: Blob; name: string }> => {
    const res = await fetch(r(repo, `/lab/experiments/${id}/pdf`))
    if (!res.ok) {
      let msg = res.statusText
      let body: unknown
      try {
        body = await res.json()
        const j = body as { detail?: unknown }
        msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail)
      } catch { /* keep the status text */ }
      throw new HttpError(res.status, msg, body)
    }
    return { blob: await res.blob(), name: `experiment-${id}.pdf` }
  },
}

export const labKeys = {
  labBlocks: (repo: string) => ['repo', repo, 'lab', 'blocks'] as const,
  labAsk: (repo: string, id: string) => ['repo', repo, 'lab', 'ask', id] as const,
  labExperiments: (repo: string) => ['repo', repo, 'lab', 'experiments'] as const,
  labExperiment: (repo: string, id: number) => ['repo', repo, 'lab', 'experiment', id] as const,
  labTicketPlans: (repo: string, id: number, ticket: number) => ['repo', repo, 'lab', 'ticket-plans', id, ticket] as const,
}
