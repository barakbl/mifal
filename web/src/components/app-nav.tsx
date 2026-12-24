import { ArrowLeftIcon, BookOpenIcon, ChartNoAxesGanttIcon, FlagIcon, FlaskConicalIcon, InboxIcon, LightbulbIcon, ListChecksIcon, KanbanSquareIcon, ListTodoIcon, ScrollTextIcon, CompassIcon, LayoutGridIcon, RocketIcon, SettingsIcon, SlidersHorizontalIcon, SparklesIcon, ToggleRightIcon, WorkflowIcon, type LucideIcon } from 'lucide-react'
import { useLocation, useSearchParams } from 'react-router'
import { useAttentionCount } from '@/features/inbox/useAttention'
import { useTriageCount } from '@/features/triage/hooks'
import { useNewFeatureCount } from '@/features/toggles/useFeature'
import { repoPath, useOptionalRepoId, useRepos } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { ChallengerMark } from '@/features/challenger/ChallengerMark'

export type NavKey = 'inbox' | 'triage' | 'overview' | 'dashboard' | 'board' | 'daily' | 'workflows' | 'knowledge' | 'followups' | 'ideas' | 'challenger' | 'lab' | 'logs' | 'manager' | 'deploy' | 'toggles' | 'skills' | 'settings'

export interface NavItem {
  /** section this item highlights on; null = never highlighted */
  key: NavKey | null
  /** full name when `label` is shortened (tab bar) */
  title?: string
  to: string
  label: string
  icon: LucideIcon
  /** pending count shown as a badge (Knowledge) */
  badge?: number
  /** `data-action` of the link, for the flows that click it (the Lab menu entry) */
  action?: 'open-lab' | 'open-attention'
}

/** Which nav section a pathname belongs to (run pages count as Board, the editor as Workflows); null = none. */
export function navKeyOf(pathname: string): NavKey | null {
  if (pathname === '/') return 'overview'
  if (pathname === '/inbox') return 'inbox'
  if (pathname === '/triage' || pathname.startsWith('/triage/')) return 'triage'
  if (pathname === '/dashboard') return 'dashboard'
  if (pathname === '/toggles') return 'toggles'
  if (pathname === '/skills') return 'skills'
  if (pathname === '/settings' || pathname.startsWith('/settings/')) return 'settings'
  const m = /^\/r\/[^/]+(\/.*)?$/.exec(pathname)
  if (!m) return null
  const rest = m[1] ?? ''
  if (rest.startsWith('/workflows') || rest.startsWith('/factories') || rest.startsWith('/f/')) return 'workflows'
  if (rest.startsWith('/daily')) return 'daily'
  if (rest.startsWith('/knowledge')) return 'knowledge'
  if (rest.startsWith('/follow-ups')) return 'followups'
  if (rest.startsWith('/ideas')) return 'ideas'
  if (rest.startsWith('/challenger')) return 'challenger'
  if (rest === '/lab' || rest.startsWith('/lab/')) return 'lab'
  if (rest.startsWith('/logs')) return 'logs'
  if (rest.startsWith('/manager')) return 'manager'
  if (rest.startsWith('/deploy')) return 'deploy'
  if (rest.startsWith('/settings')) return 'settings'
  return 'board'
}

export type NavGroup = 'all-repos'

export interface NavDestination extends NavItem {
  /** stable id: test ids (`nav-<id>`, `tab-<id>`) and palette ids (`nav.<id>`) */
  id: string
  /** `repo`: lives inside a repo; `global`: the same inside and outside a repo */
  scope: 'repo' | 'global'
  /** section heading in the More menu / sheet */
  group?: NavGroup
  keywords?: string[]
}

export const GROUP_LABELS: Record<NavGroup, string> = { 'all-repos': 'All repos' }

type Def = Omit<NavDestination, 'to' | 'badge'>

/**
 * THE nav definition: every destination once. The header, More menu, tab bar, sheet and command palette are all
 * derived from it by the functions below (order here is the order in More and the sheet).
 */
const DEFS = {
  inbox: { id: 'inbox', key: 'inbox', label: 'Inbox', icon: InboxIcon, scope: 'global', action: 'open-attention', keywords: ['needs me', 'attention', 'waiting', 'questions', 'review'] },
  triage: { id: 'triage', key: 'triage', label: 'Triage', icon: ListChecksIcon, scope: 'global', keywords: ['new issues', 'incoming', 'tickets', 'suggestion', 'board', 'recently triaged', 'undo'] },
  repos: { id: 'repos', key: 'overview', label: 'Repos', icon: LayoutGridIcon, scope: 'global', keywords: ['overview', 'home', 'list'] },
  board: { id: 'board', key: 'board', label: 'Board', icon: KanbanSquareIcon, scope: 'repo', keywords: ['home', 'issues', 'kanban'] },
  daily: { id: 'daily', key: 'daily', label: 'Daily', icon: FlagIcon, scope: 'repo', keywords: ['stand-up', 'standup', 'scrum', 'scrum master', 'agents', 'report'] },
  dashboard: { id: 'dashboard', key: 'dashboard', label: 'Dashboard', icon: ChartNoAxesGanttIcon, scope: 'repo', keywords: ['stats', 'cost', 'runs'] },
  knowledge: { id: 'knowledge', key: 'knowledge', label: 'Knowledge', icon: BookOpenIcon, scope: 'repo', keywords: ['brain', 'notes', 'wiki'] },
  followups: { id: 'followups', key: 'followups', label: 'Follow-ups', icon: ListTodoIcon, scope: 'repo', keywords: ['nice to have', 'findings', 'reviewers'] },
  ideas: { id: 'ideas', key: 'ideas', label: 'Ideas', icon: LightbulbIcon, scope: 'repo', keywords: ['spark', 'notes', 'capture', 'brief', 'later'] },
  challenger: { id: 'challenger', key: 'challenger', label: 'Challenger', icon: ChallengerMark as unknown as LucideIcon, scope: 'repo', keywords: ['doubt', 'challenges', 'budget', 'cap', 'evidence', 'fact check'] },
  lab: { id: 'lab', key: 'lab', label: 'Lab', icon: FlaskConicalIcon, scope: 'repo', action: 'open-lab', keywords: ['experiments', 'trial', 'verdict', 'compare', 'settings', 'self-check'] },
  workflows: { id: 'workflows', key: 'workflows', label: 'Workflows', icon: WorkflowIcon, scope: 'repo', keywords: ['list', 'factories', 'editor'] },
  logs: { id: 'logs', key: 'logs', label: 'Logs', icon: ScrollTextIcon, scope: 'repo', keywords: ['server', 'errors'] },
  manager: { id: 'manager', key: 'manager', label: 'Manager', icon: CompassIcon, scope: 'repo', keywords: ['activity', 'log', 'undo', 'board manager', 'suggestions'] },
  deploy: { id: 'deploy', key: 'deploy', label: 'Deploy', icon: RocketIcon, scope: 'repo', keywords: ['release', 'prod', 'production', 'verify', 'rollback', 'ship'] },
  settings: { id: 'settings', key: 'settings', label: 'Repo settings', icon: SettingsIcon, scope: 'repo', keywords: ['settings', 'runtime', 'health', 'doctor', 'limits'] },
  toggles: { id: 'toggles', key: 'toggles', label: 'Toggles', icon: ToggleRightIcon, scope: 'global', group: 'all-repos', keywords: ['feature', 'flags', 'prod'] },
  skills: { id: 'skills', key: 'skills', label: 'Skills', icon: SparklesIcon, scope: 'global', group: 'all-repos', keywords: ['library', 'chat'] },
  'global-settings': { id: 'global-settings', key: 'settings', label: 'Global settings', icon: SlidersHorizontalIcon, scope: 'global', group: 'all-repos', keywords: ['settings', 'defaults', 'limits', 'machine', 'health', 'repos', 'port'] },
} satisfies Record<string, Def>

type DefId = keyof typeof DEFS

function dest(id: DefId, repo: string | null, badge = 0): NavDestination {
  const d: NavDestination = { ...DEFS[id], to: '/' }
  const r = repo
  switch (id) {
    case 'inbox': d.to = '/inbox'; if (badge > 0) d.badge = badge; break
    case 'triage': d.to = r ? `/triage?repo=${encodeURIComponent(r)}` : '/triage'; if (badge > 0) d.badge = badge; break
    case 'repos': d.to = '/'; break
    case 'board': d.to = repoPath(r!); break
    case 'daily': d.to = repoPath(r!, '/daily'); break
    case 'dashboard': d.to = r ? `/dashboard?repo=${encodeURIComponent(r)}` : '/dashboard'; d.scope = r ? 'repo' : 'global'; break
    case 'knowledge': d.to = repoPath(r!, '/knowledge'); if (badge > 0) d.badge = badge; break
    case 'followups': d.to = repoPath(r!, '/follow-ups'); break
    case 'ideas': d.to = repoPath(r!, '/ideas'); break
    case 'challenger': d.to = repoPath(r!, '/challenger'); break
    case 'lab': d.to = repoPath(r!, '/lab'); break
    case 'workflows': d.to = repoPath(r!, '/workflows'); break
    case 'logs': d.to = repoPath(r!, '/logs'); break
    case 'manager': d.to = repoPath(r!, '/manager'); break
    case 'deploy': d.to = repoPath(r!, '/deploy'); break
    case 'settings': d.to = repoPath(r!, '/settings'); break
    case 'toggles': d.to = '/toggles'; break
    case 'skills': d.to = '/skills'; break
    case 'global-settings': d.to = '/settings'; break
  }
  return d
}

/** The way back to the last repo, offered while outside a repo. */
export interface LastRepo { id: string; name: string }
function backTo(last: LastRepo): NavDestination {
  return { id: 'back', key: null, label: `Back to ${last.name}`, icon: ArrowLeftIcon, scope: 'repo', to: repoPath(last.id) }
}

/** Items below the primary links, in More-menu order. Inside a repo: Repo settings, then "All repos". */
const REPO_MORE: DefId[] = ['workflows', 'logs', 'manager', 'deploy', 'settings', 'toggles', 'skills', 'global-settings']
const GLOBAL_MORE: DefId[] = ['toggles', 'skills', 'global-settings']

/**
 * Desktop header: a few primary links, the rest in More. Outside a repo More starts with "Back to <last repo>".
 * (The header further moves trailing primary links into More when they do not fit.)
 */
export function headerNav(repo: string | null, pending = 0, last: LastRepo | null = null, inbox = 0, triage = 0, lab = false): { primary: NavDestination[]; more: NavDestination[] } {
  if (repo) {
    return {
      primary: [dest('inbox', null, inbox), dest('triage', repo, triage), dest('board', repo), dest('daily', repo), dest('dashboard', repo), dest('knowledge', repo, pending), dest('followups', repo), dest('ideas', repo), dest('challenger', repo), ...(lab ? [dest('lab', repo)] : [])],
      more: REPO_MORE.map((id) => dest(id, repo)),
    }
  }
  return {
    primary: [dest('inbox', null, inbox), dest('triage', null, triage), dest('repos', null), dest('dashboard', null)],
    more: [...(last ? [backTo(last)] : []), ...GLOBAL_MORE.map((id) => dest(id, null))],
  }
}

/**
 * The Lab (`lab`) shows only while its toggle is on, right after Challenger.
 * Phone tab bar: Inbox, Triage, Board, Dashboard + More (the sheet, with Repos and Knowledge) in a repo. Outside a repo: Inbox,
 * Repos, Triage, Dashboard + More (the way back to the last repo, Toggles, Skills and Global settings). Five tabs, with the
 * inbox count on the first and the untriaged count on Triage, so new tickets are one tap away. The More tab shows a dot when
 * something inside the sheet has a badge or news. `sheet` is null when there is no More tab.
 */
export function tabBarNav(repo: string | null, last: LastRepo | null = null, pending = 0, inbox = 0, triage = 0, lab = false): { tabs: NavDestination[]; sheet: NavDestination[] | null } {
  if (repo) {
    return {
      tabs: [dest('inbox', null, inbox), dest('triage', repo, triage), dest('board', repo), dest('dashboard', repo)],
      sheet: [dest('repos', null), dest('daily', repo), dest('knowledge', repo, pending), dest('followups', repo), dest('ideas', repo), dest('challenger', repo), ...(lab ? [dest('lab', repo)] : []), ...REPO_MORE.map((id) => dest(id, repo))],
    }
  }
  return {
    tabs: [dest('inbox', null, inbox), dest('repos', null), dest('triage', null, triage), dest('dashboard', null)],
    sheet: [...(last ? [backTo(last)] : []), dest('toggles', null), dest('skills', null), dest('global-settings', null)],
  }
}

export interface PaletteNav { id: string; title: string; icon: LucideIcon; keywords: string[]; to: string; scope: 'repo' | 'global' }

/** Every destination as a palette command (Repos is the palette's own "All repos" command). */
export function paletteNav(repo: string | null, lab = false): PaletteNav[] {
  const ids: DefId[] = repo
    ? ['inbox', 'triage', 'board', 'daily', 'dashboard', 'knowledge', 'followups', 'ideas', 'challenger', ...(lab ? ['lab' as const] : []), 'workflows', 'logs', 'manager', 'deploy', 'settings', 'toggles', 'skills', 'global-settings']
    : ['inbox', 'triage', 'dashboard', 'toggles', 'skills', 'global-settings']
  return ids.map((id) => {
    const d = dest(id, repo)
    return { id: `nav.${d.id}`, title: id === 'global-settings' ? d.label : `Go to ${d.label}`, icon: d.icon, keywords: d.keywords ?? [], to: d.to, scope: d.scope }
  })
}

/** Splits More items into the ungrouped list and its headed groups, keeping order. */
export function moreSections(items: NavDestination[]): { group: NavGroup | null; label: string | null; items: NavDestination[] }[] {
  const plain = items.filter((i) => !i.group)
  const out: { group: NavGroup | null; label: string | null; items: NavDestination[] }[] = []
  if (plain.length) out.push({ group: null, label: null, items: plain })
  for (const g of Object.keys(GROUP_LABELS) as NavGroup[]) {
    const inGroup = items.filter((i) => i.group === g)
    // a heading only separates the group from items before it
    if (inGroup.length) out.push({ group: g, label: plain.length ? GROUP_LABELS[g] : null, items: inGroup })
  }
  return out
}

/** Whether a destination is the page at `pathname` (repo and global settings share a section key). */
export function isNavActive(item: NavDestination, pathname: string): boolean {
  if (!item.key || item.key !== navKeyOf(pathname)) return false
  return item.key !== 'settings' || (item.scope === 'global') === !pathname.startsWith('/r/')
}

/** Last-used repo if it still exists, else null. */
export function useLastRepo(): string | null {
  return useLastRepoInfo()?.id ?? null
}

/** Last-used repo (id and name) if it still exists, else null. */
export function useLastRepoInfo(): LastRepo | null {
  const { data } = useRepos()
  const r = data?.last_repo ? data.repos.find((x) => x.id === data.last_repo) : undefined
  return r ? { id: r.id, name: r.name } : null
}

/** The repo whose nav to show: the route's repo, or the one a dashboard was opened for (`?repo=<id>`); else null. */
export function useNavRepo(): string | null {
  const { pathname } = useLocation()
  const routeRepo = useOptionalRepoId()
  const [search] = useSearchParams()
  // the dashboard is global but opened from a repo with ?repo=<id>: keep that repo's nav
  const dashRepos = pathname === '/dashboard' ? search.getAll('repo') : []
  return routeRepo ?? (dashRepos.length === 1 ? dashRepos[0] : null)
}

/** Pending knowledge items of a repo (0 while unknown). */
export function usePendingKnowledge(repo: string | null): number {
  const { data } = useRepos()
  return (repo && data?.repos.find((r) => r.id === repo)?.knowledge_pending) || 0
}

/** The inbox count for the nav; the same query feeds the page, so every place shows the same number. */
export const useInboxCount = useAttentionCount

/** The untriaged-ticket count for the nav; the same query feeds the Triage page. */
export { useTriageCount }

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
