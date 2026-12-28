import type {
  ApproveNetRequest,
  NetLoopState,
  NetView,
  StartNetRequest,
  SurfaceMap,
} from '../types'
import { r, req } from './http'

export const netsApi = {
  /** Feature design: the studio's stage, budget, jobs and demo options (404 not_a_design_run) */
  /** Safety net (docs/safety-net.md): start (409 net_running with the running issue), read, retry the survey, approve. */
  listNets: (repo: string) => req<NetView[]>('GET', r(repo, '/net')),
  startNet: (repo: string, body: StartNetRequest) => req<NetView>('POST', r(repo, '/net'), body),
  getNet: (repo: string, issue: number) => req<NetView>('GET', r(repo, `/net/${issue}`)),
  retryNetSurvey: (repo: string, issue: number) => req<NetView>('POST', r(repo, `/net/${issue}/survey/retry`)),
  closeNet: (repo: string, issue: number) => req<NetView>('POST', r(repo, `/net/${issue}/close`)),
  approveNet: (repo: string, issue: number, body: ApproveNetRequest) => req<NetView>('POST', r(repo, `/net/${issue}/approve`), body),
  getNetLoop: (repo: string, issue: number) => req<NetLoopState>('GET', r(repo, `/net/${issue}/loop`)),
  pauseNetLoop: (repo: string, issue: number) => req<NetLoopState>('POST', r(repo, `/net/${issue}/loop/pause`)),
  resumeNetLoop: (repo: string, issue: number) => req<NetLoopState>('POST', r(repo, `/net/${issue}/loop/resume`)),
  setNetSettings: (repo: string, issue: number, body: { check_folders: string[] }) => req<NetView>('PUT', r(repo, `/net/${issue}/settings`), body),
  getNetSurface: (repo: string, issue: number) => req<SurfaceMap>('GET', r(repo, `/net/${issue}/surface`)),
  addNetCheck: (repo: string, issue: number) => req<NetLoopState>('POST', r(repo, `/net/${issue}/loop/add-check`)),
  fileNetBugTicket: (repo: string, issue: number, id: string) =>
    req<NetLoopState>('POST', r(repo, `/net/${issue}/loop/bugs/${encodeURIComponent(id)}/ticket`)),
  decideNetDeadCode: (repo: string, issue: number, id: string, action: 'confirm' | 'reject') =>
    req<NetLoopState>('POST', r(repo, `/net/${issue}/loop/dead-code/${encodeURIComponent(id)}/${action}`)),
}

/** Query keys; every repo-scoped key starts with `['repo', repo]` (see `./index.ts`). */
export const netsKeys = {
  nets: (repo: string) => ['repo', repo, 'nets'] as const,
  net: (repo: string, issue: number) => ['repo', repo, 'net', issue] as const,
  netLoop: (repo: string, issue: number) => ['repo', repo, 'net', issue, 'loop'] as const,
  netSurface: (repo: string, issue: number) => ['repo', repo, 'net', issue, 'surface'] as const,
}
