// SHARED CONTRACT (phase 3, docs/multirepo.md §10): the current repo comes from the `/r/:repo` route param.
import { useQuery } from '@tanstack/react-query'
import { useParams } from 'react-router'
import { api, qk } from '@/lib/api/client'
import type { RepoSummary } from '@/lib/api/types'

/** Repo-relative page kinds, used to keep the page kind when switching repos. */
export type RepoPage = 'board' | 'factories' | 'settings'

/** `/r/<repo>` + `sub` ("/factories", "/runs/42/1", …; "" or omitted = the board). */
export function repoPath(repo: string, sub = ''): string {
  return `/r/${encodeURIComponent(repo)}${sub && !sub.startsWith('/') ? `/${sub}` : sub}`
}

/** The repo id in the URL, or null outside `/r/:repo/*`. */
export function useOptionalRepoId(): string | null {
  return useParams().repo ?? null
}

/** The repo id in the URL. Only for components rendered under `/r/:repo/*` (throws elsewhere). */
export function useRepoId(): string {
  const repo = useOptionalRepoId()
  if (!repo) throw new Error('useRepoId() used outside a /r/:repo route')
  return repo
}

/** The repo list (registry + live summaries), kept fresh by SSE (`repos` and every repo event). */
export function useRepos() {
  return useQuery({ queryKey: qk.repos, queryFn: api.listRepos, staleTime: 10_000 })
}

/** Summary of the repo in the URL (undefined while loading or outside a repo). */
export function useCurrentRepo(): RepoSummary | undefined {
  const repo = useOptionalRepoId()
  const { data } = useRepos()
  return repo ? data?.repos.find((r) => r.id === repo) : undefined
}

/** Which repo page a pathname is, for "switching keeps the page kind" (run/editor pages map to the board). */
export function repoPageOf(pathname: string): RepoPage {
  const rest = pathname.replace(/^\/r\/[^/]+/, '')
  if (rest.startsWith('/factories')) return 'factories'
  if (rest.startsWith('/settings')) return 'settings'
  return 'board'
}

/** Path of `page` in `repo`. */
export function repoPagePath(repo: string, page: RepoPage): string {
  return repoPath(repo, page === 'board' ? '' : `/${page}`)
}
