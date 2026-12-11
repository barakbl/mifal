// SHARED CONTRACT (phase 3, docs/multirepo.md §10): the current repo comes from the `/r/:repo` route param.
import { createContext, createElement, useContext, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useParams } from 'react-router'
import { api, qk } from '@/lib/api/client'
import type { RepoSummary } from '@/lib/api/types'

/** Repo-relative page kinds, used to keep the page kind when switching repos. */
export type RepoPage = 'board' | 'workflows' | 'settings' | 'knowledge' | 'logs' | 'daily'

/** `/r/<repo>` + `sub` ("/workflows", "/runs/42/1", …; "" or omitted = the board). */
export function repoPath(repo: string, sub = ''): string {
  return `/r/${encodeURIComponent(repo)}${sub && !sub.startsWith('/') ? `/${sub}` : sub}`
}

/** The detail / triage screen of one untriaged ticket. */
export function triageTicketPath(repo: string, number: number): string {
  return repoPath(repo, `/triage/${number}`)
}

/** Where Skip on the last ticket, Esc and "Back" lead: the triage list on this repo, keeping the age filter. */
export function triageExitPath(repo: string, age?: string | null): string {
  const p = new URLSearchParams({ repo })
  if (age && age !== 'any') p.set('age', age)
  return `/triage?${p.toString()}`
}

const RepoScopeContext = createContext<string | null>(null)

/** Gives a subtree a repo outside `/r/:repo/*` (the Triage page's "New ticket" works on the repo picked there). */
export function RepoScope({ repo, children }: { repo: string; children: ReactNode }) {
  return createElement(RepoScopeContext.Provider, { value: repo }, children)
}

/** The repo id in the URL (or of the surrounding `RepoScope`), or null outside `/r/:repo/*`. */
export function useOptionalRepoId(): string | null {
  const scoped = useContext(RepoScopeContext)
  return useParams().repo ?? scoped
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
  if (rest.startsWith('/workflows') || rest.startsWith('/factories') || rest.startsWith('/f/')) return 'workflows'
  if (rest.startsWith('/settings')) return 'settings'
  if (rest.startsWith('/knowledge')) return 'knowledge'
  if (rest.startsWith('/logs')) return 'logs'
  if (rest.startsWith('/daily')) return 'daily'
  return 'board'
}

/** Path of `page` in `repo`. */
export function repoPagePath(repo: string, page: RepoPage): string {
  return repoPath(repo, page === 'board' ? '' : `/${page}`)
}

/** `/r/<repo>/w/<workflow>`: the board of one workflow. */
export function workflowBoardPath(repo: string, workflow: string): string {
  return repoPath(repo, `/w/${encodeURIComponent(workflow)}`)
}

/** `/r/<repo>/workflows/<id>`: the editor of one workflow. */
export function workflowEditorPath(repo: string, workflow: string, search = ''): string {
  return repoPath(repo, `/workflows/${encodeURIComponent(workflow)}${search}`)
}

const LAST_WORKFLOW_KEY = (repo: string) => `mifal:last-workflow:${repo}`

/** The workflow board last opened in a repo (browser-local; null when unknown or storage is unavailable). */
export function getLastWorkflow(repo: string): string | null {
  try {
    return window.localStorage.getItem(LAST_WORKFLOW_KEY(repo))
  } catch {
    return null
  }
}

export function setLastWorkflow(repo: string, workflow: string): void {
  try {
    window.localStorage.setItem(LAST_WORKFLOW_KEY(repo), workflow)
  } catch { /* storage blocked: the redirect just picks the first active workflow */ }
}
