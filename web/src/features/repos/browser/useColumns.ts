import { useQueries } from '@tanstack/react-query'
import { api, qk } from '@/lib/api/client'
import type { Crumb, FolderListing } from '@/lib/api/types'
import { problemOf, type BrowseProblem } from './copy'

/** What the last column (the selected folder) shows. */
export type Tail =
  | { kind: 'listing'; listing: FolderListing }
  | { kind: 'loading'; name: string; path: string }
  | { kind: 'error'; name: string; path: string; problem: BrowseProblem }

/** A column to the left of the tail: the listing of `crumb`, with the entry `selected` (a path, '' for none) highlighted. */
export interface AncestorCol { crumb: Crumb; selected: string }
export interface ColumnsPlan {
  ancestors: AncestorCol[]
  tail: Tail
  /** the columns shown are the previous ones, while another folder loads */
  busy: boolean
}

export interface PlanInput {
  /** the folder asked for, as typed or clicked ('' = home) */
  path: string
  listing: FolderListing | undefined
  /** the previous listing, while `path` loads */
  stale: FolderListing | undefined
  error: unknown
  /** the last listing that loaded (kept across an error) */
  lastGood: FolderListing | null
}

const dirname = (p: string) => p.slice(0, p.lastIndexOf('/')) || '/'
export const nameOfPath = (p: string) => p.split('/').filter(Boolean).pop() ?? '~'

function absOf(p: string, home: string | undefined): string {
  const t = p.trim()
  if (home && (t === '' || t === '~')) return home
  if (home && t.startsWith('~/')) return home + t.slice(1)
  return t.length > 1 ? t.replace(/\/+$/, '') : t
}

function fromCrumbs(crumbs: Crumb[], selectedLast: string): AncestorCol[] {
  return crumbs.map((crumb, i) => ({ crumb, selected: i < crumbs.length - 1 ? crumbs[i + 1].path : selectedLast }))
}

/** One column per level: the folders above the selected one, and the selected one itself (loaded, loading or refused). */
export function planColumns({ path, listing, stale, error, lastGood }: PlanInput): ColumnsPlan {
  if (listing) return { ancestors: fromCrumbs(listing.breadcrumbs.slice(0, -1), listing.path), tail: { kind: 'listing', listing }, busy: false }

  const ref = stale ?? lastGood
  const t = absOf(path, ref?.breadcrumbs[0]?.path)
  // the crumbs from home down to the folder that holds `t`, when `t` is below one of the folders on show
  const idx = ref ? ref.breadcrumbs.findIndex((c) => c.path === dirname(t)) : -1
  const above = ref && idx >= 0 ? ref.breadcrumbs.slice(0, idx + 1) : null

  if (error) {
    const problem = problemOf(error)
    const tail: Tail = { kind: 'error', name: nameOfPath(t), path: t, problem }
    if (above) return { ancestors: fromCrumbs(above, t), tail, busy: false }
    return { ancestors: ref ? [{ crumb: ref.breadcrumbs[0], selected: '' }] : [], tail, busy: false }
  }
  if (above) return { ancestors: fromCrumbs(above, t), tail: { kind: 'loading', name: nameOfPath(t), path: t }, busy: true }
  if (ref) return { ancestors: fromCrumbs(ref.breadcrumbs.slice(0, -1), ref.path), tail: { kind: 'listing', listing: ref }, busy: true }
  return { ancestors: [], tail: { kind: 'loading', name: path.trim() === '' ? 'Home' : nameOfPath(t), path: t }, busy: true }
}

export interface AncestorState { crumb: Crumb; selected: string; listing?: FolderListing; error?: unknown; loading: boolean }

/** The listings of the folders above the selected one. Same query keys as the browser, so the cache is shared. */
export function useAncestorListings(ancestors: AncestorCol[], showHidden: boolean): AncestorState[] {
  const results = useQueries({
    queries: ancestors.map((a) => ({
      queryKey: qk.fsBrowse(a.crumb.path, showHidden),
      queryFn: () => api.browseFolder(a.crumb.path, showHidden),
      staleTime: 2_000,
      retry: false,
    })),
  })
  return ancestors.map((a, i) => ({ ...a, listing: results[i]?.data, error: results[i]?.error ?? undefined, loading: !results[i]?.data && !results[i]?.error }))
}
