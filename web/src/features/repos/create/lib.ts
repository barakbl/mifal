import type { FolderVerdictKind, RepoJobKind } from '@/lib/api/types'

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

/** The verdicts the create flow starts from, and the job each one runs. */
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
