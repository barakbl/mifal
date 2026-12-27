import type { AutonomousStart, AutonomousStartRequest, StartChecks, UmbrellaLog, UmbrellaResult } from '../types'
import { r, req } from './http'

export const umbrellaApi = {
  /** The checks a start would run now (it creates nothing). 404 feature_off, 409 umbrellas_off / workflow_*, 503 runtime_off. */
  getStartChecks: (repo: string) => req<StartChecks>('GET', r(repo, '/umbrella/autonomous/checks')),
  startAutonomous: (repo: string, body: AutonomousStartRequest) => req<AutonomousStart>('POST', r(repo, '/umbrella/autonomous'), body),
  getUmbrellaResult: (repo: string, n: number) => req<UmbrellaResult>('GET', r(repo, `/umbrella/${n}/result`)),
  getUmbrellaLog: (repo: string, n: number) => req<UmbrellaLog>('GET', r(repo, `/umbrella/${n}/log`)),
  raiseUmbrellaLimit: (repo: string, n: number, limit_usd: number) => req<UmbrellaLog>('POST', r(repo, `/umbrella/${n}/limit`), { limit_usd }),
  fixUmbrella: (repo: string, n: number, rows: string[], words: string) =>
    req<UmbrellaResult>('POST', r(repo, `/umbrella/${n}/fix`), { rows, words }),
  dropPromise: (repo: string, n: number, promise: string) => req<UmbrellaResult>('POST', r(repo, `/umbrella/${n}/drop`), { promise }),
  approveUmbrella: (repo: string, n: number) => req<UmbrellaResult>('POST', r(repo, `/umbrella/${n}/approve`)),
}

/** Every key starts with `['repo', repo, 'umbrella', n]`: a `board` event refetches the page (lib/api/events.ts). */
export const umbrellaKeys = {
  startChecks: (repo: string) => ['repo', repo, 'umbrella', 'checks'] as const,
  umbrellaResult: (repo: string, n: number) => ['repo', repo, 'umbrella', n, 'result'] as const,
  umbrellaLog: (repo: string, n: number) => ['repo', repo, 'umbrella', n, 'log'] as const,
}
