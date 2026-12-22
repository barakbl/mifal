import type { Postmortem, TipCorrection, TipReport, TipReportParams, TipVerdictKey } from '../types'
import { enc, query, r, req } from './http'

export const tipPostmortemApi = {
  /** The verdict of each run with a Planner tip in the dates, the rules and the kept post-mortems. */
  getTipReport: (repo: string, p: TipReportParams = {}) => req<TipReport>('GET', r(repo, `/tip-report${query(p)}`)),
  /** The owner's verdict for a run (wins over the rule's), with a one-line note. */
  setTipCorrection: (repo: string, ticket: string, seq: number, verdict: TipVerdictKey, note: string) =>
    req<TipCorrection>('PUT', r(repo, `/tip-verdicts/${enc(ticket)}/${seq}`), { verdict, note }),
  takeBackTipCorrection: (repo: string, ticket: string, seq: number) => req<void>('DELETE', r(repo, `/tip-verdicts/${enc(ticket)}/${seq}`)),
  /** One Sonnet call, started by a click only. */
  writePostmortem: (repo: string, p: TipReportParams) => req<Postmortem>('POST', r(repo, '/tip-postmortems'), p),
  decideTipRule: (repo: string, id: string, index: number, action: 'accept' | 'reject', text?: string) =>
    req<Postmortem>('POST', r(repo, `/tip-postmortems/${enc(id)}/rules/${index}`), { action, text }),
  removeTipRule: (repo: string, id: string) => req<void>('DELETE', r(repo, `/tip-rules/${enc(id)}`)),
  dismissTipCompare: (repo: string) => req<void>('POST', r(repo, '/tip-compare/dismiss')),
}

export const tipPostmortemKeys = {
  tipReport: (repo: string) => ['repo', repo, 'tip-report'] as const,
}
