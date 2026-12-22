import type {
  AddJob,
  AddJobList,
  AddJobRequest,
  AddOptions,
  AddRepoRequest,
  AddRepoResult,
  FolderListing,
  FolderVerdict,
  GitHubOwners,
  GitHubRepoList,
  IgnoreResult,
  MkdirResult,
  NameFree,
  PathCompletion,
  PathInspection,
  RepoList,
  RepoSummary,
  RepoVisibility,
  ReviewResult,
  RuntimeStatus,
  UpdateRepoRequest,
} from '../types'
import { enc, r, req } from './http'

export const reposApi = {
  // ---- global (phase 3)
  listRepos: () => req<RepoList>('GET', '/api/repos'),
  getRepo: (repo: string) => req<RepoSummary>('GET', r(repo, '')),
  addRepo: (body: AddRepoRequest) => req<AddRepoResult>('POST', '/api/repos', body),
  updateRepo: (repo: string, body: UpdateRepoRequest) => req<RepoSummary>('PATCH', r(repo, ''), body),
  removeRepo: (repo: string) => req<void>('DELETE', r(repo, '')),
  setLastRepo: (id: string) => req<void>('PUT', '/api/last-repo', { id }),
  completePath: (prefix: string) => req<PathCompletion>('GET', `/api/fs/complete?prefix=${enc(prefix)}`),
  browseFolder: (path: string, showHidden: boolean) =>
    req<FolderListing>('GET', `/api/fs/browse?path=${enc(path)}&show_hidden=${showHidden}`),
  folderVerdict: (path: string) => req<FolderVerdict>('GET', `/api/fs/verdict?path=${enc(path)}`),
  makeFolder: (parent: string, name: string) => req<MkdirResult>('POST', '/api/fs/mkdir', { parent, name }),
  inspectPath: (path: string) => req<PathInspection>('GET', `/api/fs/inspect?path=${enc(path)}`),
  addOptions: () => req<AddOptions>('GET', '/api/add/options'),
  ghOwners: () => req<GitHubOwners>('GET', '/api/github/owners'),
  ghNameFree: (owner: string, name: string) => req<NameFree>('GET', `/api/github/name-free?owner=${enc(owner)}&name=${enc(name)}`),
  ghSearchRepos: (q: string) => req<GitHubRepoList>('GET', `/api/github/repos?q=${enc(q)}`),
  reviewFolder: (folder: string, visibility: RepoVisibility) => req<ReviewResult>('POST', '/api/add/review', { folder, visibility }),
  addToGitignore: (folder: string, paths: string[]) => req<IgnoreResult>('POST', '/api/add/review/ignore', { folder, paths }),
  startAddJob: (body: AddJobRequest) => req<AddJob>('POST', '/api/add/jobs', body),
  /** the job of a folder, or null when it has none */
  getAddJobFor: async (folder: string) => (await req<AddJobList>('GET', `/api/add/jobs?folder=${enc(folder)}`)).jobs[0] ?? null,
  retryAddJob: (id: string) => req<AddJob>('POST', `/api/add/jobs/${enc(id)}/retry`),
  sync: (repo: string) => req<RuntimeStatus>('POST', r(repo, '/sync')),
}

/** Query keys; every repo-scoped key starts with `['repo', repo]` (see `./index.ts`). */
export const reposKeys = {
  // global
  repos: ['repos'] as const,
  fsComplete: (prefix: string) => ['fs', 'complete', prefix] as const,
  fsInspect: (path: string) => ['fs', 'inspect', path] as const,
  fsBrowse: (path: string, hidden: boolean) => ['fs', 'browse', path, hidden] as const,
  fsVerdict: (path: string) => ['fs', 'verdict', path] as const,
  ghOwners: ['gh', 'owners'] as const,
  addOptions: ['add', 'options'] as const,
  ghNameFree: (owner: string, name: string) => ['gh', 'name', owner, name] as const,
  ghRepos: (q: string) => ['gh', 'repos', q] as const,
  addReview: (path: string, visibility: string) => ['add', 'review', path, visibility] as const,
  /** the job of a folder; the `add_job` bus event invalidates every one */
  addJob: (path: string) => ['add-job', path] as const,
  // per repo
  repo: (repo: string) => ['repo', repo] as const,
}
