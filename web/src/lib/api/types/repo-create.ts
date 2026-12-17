// The Add repo server side (#1019): GitHub account access, file review, the create / clone job.
// Mirrors server/src/mifal/schemas/add_repo.py (routes in server/src/mifal/api/add_routes.py).

export type RepoVisibility = 'private' | 'public'

/** `GET /api/github/owners`: the signed-in user, then the owners (the user first, then their organisations) */
export interface GitHubOwners { user: string; owners: string[] }

/** `GET /api/github/name-free` */
export interface NameFree { owner: string; name: string; free: boolean }

export interface GitHubRepoItem {
  full_name: string
  owner: string
  name: string
  private: boolean
  description: string | null
  pushed_at: string | null
  /** the id of the registered repo with this GitHub name, else null */
  repo_id: string | null
  already_added: boolean
}

export interface GitHubRepoList { query: string; repos: GitHubRepoItem[] }

export interface ReviewFile {
  path: string
  size: number
  secret: boolean
  /** why the file looks like a secret; never the secret itself */
  reason: string | null
  /** over 100 MB: GitHub refuses it */
  big: boolean
}

export interface ReviewResult {
  folder: string
  visibility: RepoVisibility
  /** flagged files first; cut at a limit (`truncated`) */
  files: ReviewFile[]
  secret_count: number
  big_count: number
  warning: 'none' | 'normal' | 'strong'
  total: number
  truncated: boolean
}

export interface IgnoreResult { added: string[]; already: string[] }

/** `GET /api/add/options`: what the dialog starts from (R45) */
export interface AddOptions { design_available: boolean; owner: string; visibility: RepoVisibility; parent: string }

export type AddJobKind = 'create' | 'clone'
export type AddJobStepId = 'folder' | 'git_init' | 'starter_files' | 'gh_repo_create' | 'commit' | 'push' | 'clone' | 'add'
export type AddJobStepStatus = 'pending' | 'running' | 'done' | 'failed'
export type AddJobStatus = 'running' | 'failed' | 'interrupted' | 'done'

export interface AddJobStep { id: AddJobStepId; status: AddJobStepStatus; error: string | null }

export interface AddJob {
  id: string
  kind: AddJobKind
  folder: string
  /** "~"-relative */
  display: string
  /** "owner/name" */
  github: string | null
  visibility: RepoVisibility
  steps: AddJobStep[]
  status: AddJobStatus
  /** set when the job is done */
  repo_id: string | null
  failed_step: AddJobStepId | null
  error: string | null
  updated_at: string
}

export interface AddJobList { jobs: AddJob[] }

/** `POST /api/add/jobs` */
export interface AddJobRequest {
  kind: AddJobKind
  folder: string
  owner?: string
  name?: string
  visibility?: RepoVisibility
  description?: string
  /** clone: `owner/name` or a GitHub URL */
  source?: string
  seed_design?: boolean
}
