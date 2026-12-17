import type { AddJob, AddJobStepId, FolderVerdictKind, GitHubOwners } from '@/lib/api/types'

/** "github.com/owner/name(.git)", "git@github.com:owner/name", or "owner/name" → "owner/name"; null when it is none of those. */
export function parseRepoRef(q: string): string | null {
  const t = q.trim()
  const m = t.match(/github\.com[/:]([\w.-]+)\/([\w.-]+?)(?:\.git)?\/?$/) ?? t.match(/^([\w.-]+)\/([\w.-]+)$/)
  return m ? `${m[1]}/${m[2]}` : null
}

export function fmtSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(bytes < 10 * 1024 ? 1 : 0)} KB`
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(bytes < 10 * 1024 * 1024 ? 1 : 0)} MB`
  return `${(bytes / 1024 / 1024 / 1024).toFixed(1)} GB`
}

/** create = new project in an empty folder, files = after review, history = existing git repo without a remote */
export type RepoJobKind = 'create' | 'files' | 'history'

/** The verdicts the create flow starts from, and the flow each one runs. */
export function jobKindOf(v: FolderVerdictKind): RepoJobKind | null {
  if (v === 'empty') return 'create'
  if (v === 'files_no_git') return 'files'
  if (v === 'git_no_remote') return 'history'
  return null
}

const NAME_RE = /^[A-Za-z0-9._-]+$/
export function validRepoName(name: string): boolean {
  return NAME_RE.test(name) && name !== '.' && name !== '..' && !name.endsWith('.git')
}

export function folderName(display: string): string {
  return display.split('/').filter(Boolean).pop() ?? display
}

/** "2 d ago" style, from an ISO time; `now` is injectable for tests. */
export function ago(iso: string, now = Date.now()): string {
  const s = Math.max(0, (now - new Date(iso).getTime()) / 1000)
  if (s < 3600) return `${Math.max(1, Math.round(s / 60))} min ago`
  if (s < 86400) return `${Math.round(s / 3600)} h ago`
  if (s < 86400 * 30) return `${Math.round(s / 86400)} d ago`
  return new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

export const GITIGNORE_TEMPLATES = ['None', 'Node', 'Python', 'Go', 'Rust', 'Swift']
export const LICENSES = ['None', 'MIT', 'Apache-2.0', 'GPL-3.0', 'BSD-3-Clause']

/** What a failed job step shows: never a raw absolute home path. */
export function scrubHome(text: string): string {
  return text.replace(/\/(?:Users|home)\/[^/\s'"]+/g, '~')
}

export interface OwnerOption { login: string; kind: 'user' | 'org' }

/** The signed-in user first, then the organisations. */
export function ownerOptions(o: GitHubOwners): OwnerOption[] {
  const logins = [o.user, ...o.owners.filter((l) => l !== o.user)].filter(Boolean)
  return logins.map((login) => ({ login, kind: login === o.user ? 'user' : 'org' }))
}

export const STEP_LABEL: Record<AddJobStepId, string> = {
  folder: 'Make the folder',
  git_init: 'Start git',
  starter_files: 'Write the starter files',
  gh_repo_create: 'Create the GitHub repo',
  commit: 'Commit the files',
  push: 'Push to GitHub',
  clone: 'Clone from GitHub',
  add: 'Add to mifal',
}

export const STEP_DETAIL: Record<AddJobStepId, string> = {
  folder: 'The folder is created if it is missing',
  git_init: 'git init, on the main branch',
  starter_files: 'README and .gitignore, only if the folder has none',
  gh_repo_create: 'Owner and name are checked, then the repo is created',
  commit: 'One commit with the reviewed files',
  push: 'Sets the new repo as origin',
  clone: 'gh repo clone into the folder',
  add: 'Registers the folder in mifal',
}

/** "owner/name" of a job, else the folder's name. */
export function jobName(job: AddJob): string {
  return job.github ? (job.github.split('/')[1] ?? job.github) : folderName(job.display)
}
