import { Hint } from '@/components/hint'
import { Link, useLocation } from 'react-router'
import { isNavActive, NavBadge, tabBarNav, TogglesDot, useLastRepoInfo, useInboxCount, useNavRepo, useTriageCount, usePendingKnowledge } from '@/components/app-nav'
import { MoreSheet } from '@/components/more-sheet'
import { cn } from '@/lib/utils'

/** The design studio's focus view: a full-screen page with no app chrome (no tab bar, no update banner). */
export function isFocusView(pathname: string) {
  return /^\/r\/[^/]+\/design\/[^/]+\/view\/?$/.test(pathname)
}

/** Routes that bring their own mobile chrome (the editor, the focus view) and so hide the tab bar. */
export function hasOwnMobileChrome(pathname: string) {
  return /^\/r\/[^/]+\/workflows\/[^/]/.test(pathname) || isFocusView(pathname)
}

const TAB_CLASS = 'relative flex min-h-11 min-w-0 flex-1 flex-col items-center justify-center gap-0.5 px-0.5 text-[10.5px] font-medium text-muted-foreground outline-none transition-colors focus-visible:bg-muted active:bg-muted'
const TAB_ACTIVE = 'text-foreground'

/**
 * Fixed bottom tab bar (below md): five equal tabs, never scrolling. In a repo: Inbox, Repos, Board, Dashboard and
 * More (a sheet with Knowledge and the rest). Safe-area aware; pages reserve room via `TAB_BAR_PAD`.
 */
export function MobileTabBar() {
  const { pathname } = useLocation()
  const repo = useNavRepo()
  const last = useLastRepoInfo()
  const pending = usePendingKnowledge(repo)
  const inbox = useInboxCount()
  const triage = useTriageCount()
  if (hasOwnMobileChrome(pathname)) return null
  const { tabs, sheet } = tabBarNav(repo, last, pending, inbox, triage)
  return (
    <nav
      aria-label="Primary"
      data-testid="mobile-tab-bar"
      className="fixed inset-x-0 bottom-0 z-40 border-t bg-background/90 pb-[env(safe-area-inset-bottom)] backdrop-blur-md supports-[backdrop-filter]:bg-background/80 md:hidden"
    >
      <ul className="mx-auto grid h-14 max-w-md grid-cols-5">
        {tabs.map((item) => {
          const active = isNavActive(item, pathname)
          const Icon = item.icon
          return (
            <li key={item.id} className="flex min-w-0">
              <Link to={item.to} aria-current={active ? 'page' : undefined} data-testid={`tab-${item.id}`} className={cn(TAB_CLASS, active && TAB_ACTIVE)}>
                {active && <span aria-hidden className="absolute inset-x-6 top-0 h-0.5 rounded-b-full bg-brand" />}
                <span className="relative">
                  <Icon className={cn('size-5', active && 'text-brand')} />
                  {item.badge ? <NavBadge count={item.badge} className="absolute -top-1.5 left-3" /> : null}
                  {item.id === 'toggles' && <TogglesDot className="absolute -top-0.5 -right-1" />}
                </span>
                <Hint focusable={false} text={item.title ?? item.label}><span className="max-w-full truncate">{item.label}</span></Hint>
              </Link>
            </li>
          )
        })}
        {sheet && (
          <li className="flex min-w-0">
            <MoreSheet items={sheet} pathname={pathname} tabClass={TAB_CLASS} activeClass={TAB_ACTIVE} />
          </li>
        )}
      </ul>
    </nav>
  )
}

/** Bottom padding that keeps content clear of the tab bar on mobile. */
export const TAB_BAR_PAD = 'max-md:pb-[calc(3.5rem+env(safe-area-inset-bottom))]'
/** Sticky bars that float above the tab bar on phones: its height (h-14, 3.5rem) plus a 1rem gap. */
export const ABOVE_TAB_BAR = 'max-md:bottom-[calc(4.5rem+env(safe-area-inset-bottom))]'
