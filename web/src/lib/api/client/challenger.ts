import type {
  Challenge,
  ChallengeActions,
  ChallengeBudget,
  ChallengeBudgetMeter,
  ChallengeDetail,
  ChallengeDropped,
  ChallengeLastLook,
  ChallengeLookRequest,
  ChallengeLookResult,
  ChallengeMarker,
  ChallengeRequestAnswered,
  ChallengeUndoResult,
  ChallengerNumbers,
  ChallengerOwn,
  FactCheck,
  FactCheckDetail,
  Regression,
  RegressionAnswer,
  Ruling,
} from '../types'
import { query, r, req } from './http'

export const challengerApi = {
  /** The challenges raised about runs (newest first); the panel picks the ones whose run is this one. */
  getRunChallenges: (repo: string) => req<Challenge[]>('GET', r(repo, '/challenges?target=run')),
  getChallengeBudget: (repo: string) => req<ChallengeBudgetMeter>('GET', r(repo, '/challenges/budget')),
  /** #1215: the guessed cause of bug `n`, the candidates and the answers so far. */
  getRegression: (repo: string, n: number) => req<Regression>('GET', r(repo, `/challenges/regressions/${n}`)),
  regressionConfirm: (repo: string, n: number) => req<RegressionAnswer>('POST', r(repo, `/challenges/regressions/${n}/confirm`)),
  regressionChange: (repo: string, n: number, ticket: number) => req<RegressionAnswer>('POST', r(repo, `/challenges/regressions/${n}/change`), { ticket }),
  regressionNone: (repo: string, n: number) => req<RegressionAnswer>('POST', r(repo, `/challenges/regressions/${n}/not-regression`)),
  /** the Challenger (docs/challenger.md): 404 `feature_off` while the toggle is off */
  getChallenges: (repo: string, f: { target?: string; state?: string } = {}) => {
    const q = new URLSearchParams(Object.entries(f).filter((e): e is [string, string] => Boolean(e[1])))
    return req<Challenge[]>('GET', r(repo, `/challenges${q.size ? `?${q}` : ''}`))
  },
  /** #1203: the five numbers per repo and for all (404 `feature_off` while the toggle is off); `repo` repeats */
  getChallengerNumbers: (p: { from?: string; to?: string; repo?: string[]; tz?: string; bucket?: 'day' | 'week' } = {}) =>
    req<ChallengerNumbers>('GET', `/api/dashboard/challenger${query(p)}`),
  getChallengerOwn: (p: { repo?: string[]; days?: number } = {}) => req<ChallengerOwn>('GET', `/api/dashboard/challenger/own${query(p)}`),
  getChallengeMarkers: (repo: string, days = 90) => req<ChallengeMarker[]>('GET', r(repo, `/challenges/markers?days=${days}`)),
  /** the own actions of the last `days` days (retired notes of the Knowledge page) */
  getChallengeActions: (repo: string, days = 30) => req<ChallengeActions>('GET', r(repo, `/challenges/actions?days=${days}`)),
  /** take an own action back: 409 when it was undone already or the note changed since (the reason is in the error) */
  undoChallengeAction: (repo: string, id: number) => req<ChallengeUndoResult>('POST', r(repo, `/challenges/actions/${id}/undo`)),
  dismissChallenge: (repo: string, id: number, reason: string) => req<Challenge>('POST', r(repo, `/challenges/${id}/dismiss`), { reason }),
  getFactChecks: (repo: string) => req<FactCheck[]>('GET', r(repo, '/fact-checks')),
  getChallengeBudgetFull: (repo: string) => req<ChallengeBudget>('GET', r(repo, '/challenges/budget')),
  /** Take an applied change back (#1217/#1219): reverses an own action first; 404 nothing applied, 409 undone already or the note changed since */
  undoChallenge: (repo: string, id: number) => req<Challenge>('POST', r(repo, `/challenges/${id}/undo`)),
  getChallengeLastLook: (repo: string) => req<ChallengeLastLook | null>('GET', r(repo, '/challenges/last-look')),
  getChallenge: (repo: string, id: number) => req<ChallengeDetail>('GET', r(repo, `/challenges/${id}`)),
  acceptChallenge: (repo: string, id: number) => req<Challenge>('POST', r(repo, `/challenges/${id}/accept`)),
  /** #1447: compute the cases of a rule's card again and give back the fresh card; 409 `claim_gone` when it no longer holds (the card closed itself) */
  checkChallenge: (repo: string, id: number) => req<Challenge>('POST', r(repo, `/challenges/${id}/check`)),
  linkChallengeTicket: (repo: string, id: number, ticket: number) => req<Challenge>('POST', r(repo, `/challenges/${id}/ticket`), { ticket }),
  /** Allow or deny one request of a look (#1264). 409 answered already; 429 the second look hit the weekly cap. */
  answerChallengeRequest: (repo: string, id: number, requestId: number, answer: 'allow' | 'deny') =>
    req<ChallengeRequestAnswered>('POST', r(repo, `/challenges/${id}/requests/${requestId}/answer`), { answer }),
  /** Run the second look again after one that was refused or failed (#1264). */
  retryChallengeSecondLook: (repo: string, id: number) => req<ChallengeLookResult>('POST', r(repo, `/challenges/${id}/second-look`)),
  challengeLook: (repo: string, body: ChallengeLookRequest) => req<ChallengeLookResult>('POST', r(repo, '/challenges/look'), body),
  getRulings: (repo: string, all = false) => req<Ruling[]>('GET', r(repo, `/challenges/rulings${all ? '?all=true' : ''}`)),
  revokeRuling: (repo: string, id: number) => req<Ruling>('POST', r(repo, `/challenges/rulings/${id}/revoke`)),
  getFactCheck: (repo: string, id: number) => req<FactCheckDetail>('GET', r(repo, `/fact-checks/${id}`)),
  runFactCheck: (repo: string, id: number) => req<FactCheckDetail>('POST', r(repo, `/fact-checks/${id}/run`)),
  approveFactCheck: (repo: string, id: number) => req<FactCheckDetail>('POST', r(repo, `/fact-checks/${id}/approve`)),
  denyFactCheck: (repo: string, id: number) => req<FactCheckDetail>('POST', r(repo, `/fact-checks/${id}/deny`)),
  getChallengeDropped: (repo: string) => req<ChallengeDropped>('GET', r(repo, '/challenges/dropped')),
}

/** Query keys; every repo-scoped key starts with `['repo', repo]` (see `./index.ts`). */
export const challengerKeys = {
  challengerNumbers: (p: object) => ['dashboard', 'challenger', p] as const,
  challengerOwn: (p: object) => ['dashboard', 'challenger', 'own', p] as const,
  challengeMarkers: (repo: string) => ['repo', repo, 'challenges', 'markers'] as const,
  challengeActions: (repo: string) => ['repo', repo, 'challenges', 'actions'] as const,
  factChecks: (repo: string) => ['repo', repo, 'fact-checks'] as const,
  challenges: (repo: string, f: object = {}) => ['repo', repo, 'challenges', f] as const,
  challengeBudgetFull: (repo: string) => ['repo', repo, 'challenges', 'budget'] as const,
  challengeLastLook: (repo: string) => ['repo', repo, 'challenges', 'last-look'] as const,
  challenge: (repo: string, id: number) => ['repo', repo, 'challenges', 'one', id] as const,
  rulings: (repo: string, all: boolean) => ['repo', repo, 'challenges', 'rulings', all] as const,
  factCheck: (repo: string, id: number) => ['repo', repo, 'fact-checks', id] as const,
  challengeDropped: (repo: string) => ['repo', repo, 'challenges', 'dropped'] as const,
  runChallenges: (repo: string) => ['repo', repo, 'challenges', 'run'] as const,
  challengeBudget: (repo: string) => ['repo', repo, 'challenges', 'budget'] as const,
  regression: (repo: string, n: number) => ['repo', repo, 'regression', n] as const,
}
