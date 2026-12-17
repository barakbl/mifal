// The create / clone job API behind the Add repo dialog (docs/design/1014-*). Paths are absolute; `display` is "~"-relative.

export interface GhOwner { login: string; kind: 'user' | 'org'; name: string }

/** `valid` false = the name has characters GitHub refuses; `free` is only meaningful when valid */
export interface NameCheck { valid: boolean; free: boolean }

export type RepoVisibility = 'private' | 'public'

export interface StarterFiles { readme: boolean; gitignore: string; license: string }

export interface GhRepo {
  full_name: string
  private: boolean
  description: string | null
  pushed_at: string | null
  /** set when the repo is already added to mifal */
  repo_id: string | null
}

export interface ReviewFile {
  path: string
  size: number
  flag: 'secret' | 'big' | null
  reason: string | null
  /** already listed in .gitignore by "Add to .gitignore" */
  ignored: boolean
}

export interface ReviewResult { path: string; files: ReviewFile[] }

/** create = new project in an empty folder, files = after review, history = existing git repo without a remote, clone */
export type RepoJobKind = 'create' | 'files' | 'history' | 'clone'
export type RepoJobStepKey = 'folder' | 'git_init' | 'starter' | 'gh_create' | 'remote' | 'commit' | 'push' | 'clone' | 'add'
export type RepoJobStepStatus = 'pending' | 'running' | 'done' | 'failed'

export interface RepoJobStep {
  key: RepoJobStepKey
  label: string
  detail: string
  status: RepoJobStepStatus
  /** seconds, once done */
  seconds: number | null
  error: string | null
  /** one line on what to do next, for a failed step */
  next: string | null
}

export interface RepoJob {
  path: string
  display: string
  kind: RepoJobKind
  name: string
  owner: string | null
  visibility: RepoVisibility | null
  steps: RepoJobStep[]
  state: 'running' | 'failed' | 'done'
  started_at: string
  /** set when the job is done */
  repo_id: string | null
}

export interface RepoJobStart {
  kind: RepoJobKind
  path: string
  name: string
  owner: string
  visibility: RepoVisibility
  description: string
  starter: StarterFiles
  /** "owner/name" for a clone */
  clone: string | null
  /** clone into a new folder named after the repo (path is the parent) */
  into_new_folder: boolean
}
