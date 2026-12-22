import type {
  Board,
  MergeRules,
  MergeRunResult,
} from '../types'
import { r, req } from './http'

export const mergeApi = {
  getMergeRules: (repo: string, workflow: string) => req<MergeRules>('GET', r(repo, `/workflows/${workflow}/merge-rules`)),
  getMergeCheckNames: (repo: string, workflow: string) =>
    req<{ names: string[] }>('GET', r(repo, `/workflows/${workflow}/merge-rules/check-names`)),
  putMergeRules: (repo: string, workflow: string, body: MergeRules) =>
    req<MergeRules>('PUT', r(repo, `/workflows/${workflow}/merge-rules`), body),
  runMerge: (repo: string, workflow: string, number?: number) =>
    req<MergeRunResult>('POST', r(repo, `/workflows/${workflow}/merge`), { number: number ?? null }),
  overrideBaseHealth: (repo: string, workflow: string, sha: string) =>
    req<Board>('POST', r(repo, `/workflows/${workflow}/base-health/override`), { sha }),
  rerunBaseHealth: (repo: string, workflow: string) =>
    req<Board>('POST', r(repo, `/workflows/${workflow}/base-health/rerun`)),
}

/** Query keys; every repo-scoped key starts with `['repo', repo]` (see `./index.ts`). */
export const mergeKeys = {
  mergeCheckNames: (repo: string, id: string) => ['repo', repo, 'workflow', id, 'merge-rules', 'check-names'] as const,
  mergeRules: (repo: string, id: string) => ['repo', repo, 'workflow', id, 'merge-rules'] as const,
}
