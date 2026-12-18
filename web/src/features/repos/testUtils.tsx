import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { TooltipProvider } from '@/components/ui/tooltip'
import type { RepoCounts, RepoList, RepoSummary, RuntimeStatus } from '@/lib/api/types'

export const RUNTIME: RuntimeStatus = {
  state: 'running', external_owner: null, active_workflows: ['default'], repo: 'acme/widgets', running: 0, queued: 0,
  max_concurrent: 3, last_sync_at: null, sync_error: null, poll_interval_override_s: null, idle: false, poll_every_s: 30, needs_setup: [],
}
const COUNTS: RepoCounts = { backlog: 0, ready: 0, running: 0, failed: 0, in_review: 0, review: 0, done: 0 }

export function makeRepo(over: Partial<RepoSummary> = {}): RepoSummary {
  return {
    id: 'widgets', name: 'Widgets', path: '/Users/me/dev/widgets', github: 'acme/widgets', position: 0,
    added_at: '2026-11-01T00:00:00Z', state: 'ok', state_detail: null, runtime: RUNTIME, counts: COUNTS, live: [], workflows: [], ...over,
  }
}
export function makeList(repos: RepoSummary[], over: Partial<RepoList> = {}): RepoList {
  return { repos, last_repo: null, running_total: 0, max_concurrent_total: 5, ...over }
}

/** Renders `ui` at `path` (route pattern `route`) inside the providers the app has; returns the router. */
export function renderApp(ui: React.ReactNode, { path = '/', route = '/' }: { path?: string; route?: string } = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const router = createMemoryRouter(
    [
      { path: route, element: ui },
      { path: '*', element: <div data-testid="elsewhere" /> },
    ],
    { initialEntries: [path] },
  )
  const utils = render(
    <QueryClientProvider client={qc}>
      <TooltipProvider><RouterProvider router={router} /></TooltipProvider>
    </QueryClientProvider>,
  )
  return { router, qc, ...utils }
}

/** `mobile`: the 767px query matches (the phone layout); by default no query matches (desktop). */
export function stubMatchMedia(mobile = false) {
  window.matchMedia = ((q: string) => ({
    matches: mobile && q === '(max-width: 767px)', media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {},
  })) as unknown as typeof window.matchMedia
}
