import { BookOpenIcon, ChartNoAxesGanttIcon, KanbanSquareIcon, ListTodoIcon, ScrollTextIcon, LayoutGridIcon, SettingsIcon, SparklesIcon, ToggleRightIcon, WorkflowIcon, type LucideIcon } from 'lucide-react'
import { Link, useLocation, useSearchParams } from 'react-router'
import { useNewFeatureCount } from '@/features/toggles/useFeature'
import { repoPath, useOptionalRepoId, useRepos } from '@/lib/repo'
import { cn } from '@/lib/utils'

export type NavKey = 'overview' | 'dashboard' | 'board' | 'workflows' | 'knowledge' | 'followups' | 'logs' | 'toggles' | 'skills' | 'settings'

export interface NavItem {
  key: NavKey
  to: string
  label: string
  icon: LucideIcon
  /** pending count shown as a badge (Knowledge) */
  badge?: number
}

/** Which nav section a pathname belongs to (run pages count as Board, the editor as Workflows); null = none. */
export function navKeyOf(pathname: string): NavKey | null {
  if (pathname === '/') return 'overview'
  if (pathname === '/dashboard') return 'dashboard'
  if (pathname === '/toggles') return 'toggles'
  if (pathname === '/skills') return 'skills'
  if (pathname === '/settings' || pathname.startsWith('/settings/')) return 'settings'
  const m = /^\/r\/[^/]+(\/.*)?$/.exec(pathname)
  if (!m) return null
  const rest = m[1] ?? ''
  if (rest.startsWith('/workflows') || rest.startsWith('/factories') || rest.startsWith('/f/')) return 'workflows'
  if (rest.startsWith('/knowledge')) return 'knowledge'
  if (rest.startsWith('/follow-ups')) return 'followups'
  if (rest.startsWith('/logs')) return 'logs'
  if (rest.startsWith('/settings')) return 'settings'
  return 'board'
}

/** Feature toggles of every service with a prod: global, so the same inside and outside a repo. */
const TOGGLES_ITEM: NavItem = { key: 'toggles', to: '/toggles', label: 'Toggles', icon: ToggleRightIcon }

/** The skills library: global, so the same inside and outside a repo. */
const SKILLS_ITEM: NavItem = { key: 'skills', to: '/skills', label: 'Skills', icon: SparklesIcon }

/** Nav items for the desktop header: repo pages inside a repo, overview + global settings outside. */
export function repoNavItems(repo: string | null, pending = 0): NavItem[] {
  if (repo) {
    return [
      { key: 'board', to: repoPath(repo), label: 'Board', icon: KanbanSquareIcon },
      { key: 'dashboard', to: `/dashboard?repo=${encodeURIComponent(repo)}`, label: 'Dashboard', icon: ChartNoAxesGanttIcon },
      { key: 'workflows', to: repoPath(repo, '/workflows'), label: 'Workflows', icon: WorkflowIcon },
      { key: 'knowledge', to: repoPath(repo, '/knowledge'), label: 'Knowledge', icon: BookOpenIcon, badge: pending },
      { key: 'followups', to: repoPath(repo, '/follow-ups'), label: 'Follow-ups', icon: ListTodoIcon },
      { key: 'logs', to: repoPath(repo, '/logs'), label: 'Logs', icon: ScrollTextIcon },
      TOGGLES_ITEM,
      SKILLS_ITEM,
      { key: 'settings', to: repoPath(repo, '/settings'), label: 'Settings', icon: SettingsIcon },
    ]
  }
  return [
    { key: 'overview', to: '/', label: 'Repos', icon: LayoutGridIcon },
    { key: 'dashboard', to: '/dashboard', label: 'Dashboard', icon: ChartNoAxesGanttIcon },
    TOGGLES_ITEM,
    SKILLS_ITEM,
    { key: 'settings', to: '/settings', label: 'Settings', icon: SettingsIcon },
  ]
}

/**
 * Items for the mobile tab bar: Repos (overview) always; Board/Workflows/Settings target the current repo, else the
 * last-used repo; with neither, only Repos and (global) Settings remain.
 */
export function tabBarItems(repo: string | null, lastRepo: string | null, pending = 0): NavItem[] {
  const target = repo ?? lastRepo
  const overview: NavItem = { key: 'overview', to: '/', label: 'Repos', icon: LayoutGridIcon }
  const dashboard: NavItem = { key: 'dashboard', to: '/dashboard', label: 'Dashboard', icon: ChartNoAxesGanttIcon }
  if (!target) return [overview, dashboard, TOGGLES_ITEM, SKILLS_ITEM, { key: 'settings', to: '/settings', label: 'Settings', icon: SettingsIcon }]
  const [board, repoDashboard, workflows, knowledge, followups, logs, toggles, skills, settings] = repoNavItems(target, pending)
  return [overview, board, repo ? repoDashboard : dashboard, workflows, knowledge, followups, logs, toggles, skills, repo ? settings : { ...settings, to: '/settings' }]
}

/** Last-used repo if it still exists, else null. */
export function useLastRepo(): string | null {
  const { data } = useRepos()
  const id = data?.last_repo ?? null
  return id && data?.repos.some((r) => r.id === id) ? id : null
}

/** Pending knowledge items of a repo (0 while unknown). */
export function usePendingKnowledge(repo: string | null): number {
  const { data } = useRepos()
  return (repo && data?.repos.find((r) => r.id === repo)?.knowledge_pending) || 0
}

/** Small count pill for a nav item. */
export function NavBadge({ count, className }: { count: number; className?: string }) {
  if (count <= 0) return null
  return (
    <span
      data-testid="nav-badge"
      aria-label={`${count} pending`}
      className={cn('inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-brand px-1 text-[10px] font-semibold tabular-nums leading-none text-brand-foreground', className)}
    >
      {count > 99 ? '99+' : count}
    </span>
  )
}

/** A small dot: something is new on this item (a toggle that arrived since the Toggles page was last opened). */
export function NavDot({ className }: { className?: string }) {
  return (
    <span data-testid="nav-dot" role="img" aria-label="New" className={cn('inline-block size-2 rounded-full bg-brand', className)} />
  )
}

/** The dot of the Toggles nav item; nothing while no toggle is new. */
export function TogglesDot({ className }: { className?: string }) {
  return useNewFeatureCount() > 0 ? <NavDot className={className} /> : null
}

/** Primary navigation in the desktop header. */
export function AppNav({ className }: { className?: string }) {
  const { pathname } = useLocation()
  const routeRepo = useOptionalRepoId()
  const [search] = useSearchParams()
  // the dashboard is global but opened from a repo with ?repo=<id>: keep that repo's nav
  const dashRepos = pathname === '/dashboard' ? search.getAll('repo') : []
  const repo = routeRepo ?? (dashRepos.length === 1 ? dashRepos[0] : null)
  const section = navKeyOf(pathname)
  const pending = usePendingKnowledge(repo)
  return (
    <nav aria-label="Primary" className={cn('flex items-center gap-0.5', className)}>
      {repoNavItems(repo, pending).map((item) => {
        const active = item.key === section
        return (
          <Link
            key={item.key}
            to={item.to}
            aria-current={active ? 'page' : undefined}
            data-testid={`nav-${item.key === 'overview' ? 'repos' : item.key}`}
            className={cn(
              'relative inline-flex h-8 items-center gap-1.5 rounded-md px-3 text-sm font-medium outline-none transition-colors focus-visible:ring-3 focus-visible:ring-ring/50',
              active ? 'text-foreground' : 'text-muted-foreground hover:bg-muted hover:text-foreground',
            )}
          >
            {item.label}
            {item.badge ? <NavBadge count={item.badge} /> : null}
            {item.key === 'toggles' && <TogglesDot />}
            {active && <span aria-hidden className="absolute inset-x-3 -bottom-[11px] h-0.5 rounded-full bg-brand" />}
          </Link>
        )
      })}
    </nav>
  )
}
