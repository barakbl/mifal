import { HttpError } from '@/lib/api/client'
import type { FolderVerdictKind } from '@/lib/api/types'

/** Plain wording for the folder browser. Never the server's raw message, a status code or an absolute home path. */
export type BrowseProblem = 'outside_home' | 'unreadable' | 'not_found' | 'other'

export function problemOf(e: unknown): BrowseProblem {
  if (!(e instanceof HttpError)) return 'other'
  const reason = (e.body as { reason?: unknown } | undefined)?.reason
  if (reason === 'outside_home' || (e.status === 403 && reason === undefined)) return 'outside_home'
  if (reason === 'unreadable') return 'unreadable'
  if (reason === 'not_found' || e.status === 404) return 'not_found'
  return 'other'
}

export const PROBLEM_COPY: Record<BrowseProblem, { title: string; body: string; back: string }> = {
  outside_home: { title: 'Outside your home folder', body: 'Browsing is limited to ~.', back: 'Back to ~' },
  unreadable: {
    title: 'mifal can’t read this folder',
    body: 'Check its permissions or pick another folder.',
    back: 'Back to ~',
  },
  not_found: { title: 'This folder isn’t there', body: 'It may have been moved or deleted.', back: 'Back to ~' },
  other: { title: 'Couldn’t open this folder', body: 'Try again, or pick another folder.', back: 'Back to ~' },
}

export type NewFolderProblem = 'exists' | 'bad_name' | 'unwritable' | 'other'

export function newFolderProblem(e: unknown): NewFolderProblem {
  if (!(e instanceof HttpError)) return 'other'
  const reason = (e.body as { reason?: unknown } | undefined)?.reason
  if (reason === 'exists' || e.status === 409) return 'exists'
  if (reason === 'bad_name' || e.status === 422) return 'bad_name'
  if (reason === 'unreadable' || reason === 'write_failed' || e.status === 403) return 'unwritable'
  return 'other'
}

export const BAD_NAME_TEXT = 'Use a plain name: no "/", no "..", not starting with a dot.'

/** Client pre-check, so the common mistake needs no round trip. */
export function validFolderName(name: string): boolean {
  const n = name.trim()
  return n !== '' && n !== '..' && !n.includes('/') && !n.includes('\\') && !n.startsWith('.') && !n.includes('\0')
}

export function newFolderText(p: NewFolderProblem, name: string, parent: string): string {
  switch (p) {
    case 'exists': return `A folder named "${name}" already exists in ${parent}. Nothing was changed.`
    case 'bad_name': return BAD_NAME_TEXT
    case 'unwritable': return `mifal can’t create a folder in ${parent}. Check its permissions.`
    default: return 'Couldn’t create the folder. Try again.'
  }
}

export interface Offer { title: string; body: string; cta: string }

/** The create offers; their buttons arrive with #1022, so for now they read as text only. */
export const CREATE_OFFERS: Partial<Record<FolderVerdictKind, Offer>> = {
  empty: {
    title: 'Create a new project',
    body: 'This folder is empty. mifal makes the GitHub repo, adds starter files, commits, pushes and adds it, in one go.',
    cta: 'Create a new project',
  },
  files_no_git: {
    title: 'Create after review',
    body: 'This folder has files and no git yet. You pick the GitHub repo, then see every file git would commit, with likely secrets and big files flagged, before anything is pushed.',
    cta: 'Set up the repo',
  },
  git_no_remote: {
    title: 'Create on GitHub and push history',
    body: 'A git repo with no GitHub remote. mifal creates the repo, adds it as origin, pushes every branch and adds it.',
    cta: 'Create and push',
  },
}

/** A path safe to paste into a shell: quoted when it holds anything but plain path characters. */
export function shellPath(p: string): string {
  if (/^[\w@%+=:,./~-]+$/.test(p)) return p
  if (p.startsWith('~/')) return `~/${shellPath(p.slice(2))}` // keep the tilde outside the quotes: it must expand
  return `'${p.replace(/'/g, `'\\''`)}'`
}
