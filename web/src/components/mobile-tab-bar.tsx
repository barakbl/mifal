import { useEffect, useRef } from 'react'
import { Link, useLocation } from 'react-router'
import { NavBadge, navKeyOf, TogglesDot, tabBarItems, useLastRepo, usePendingKnowledge } from '@/components/app-nav'
import { useOptionalRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'

/** Routes that bring their own mobile chrome (the editor) and so hide the tab bar. */
export function hasOwnMobileChrome(pathname: string) {
  return /^\/r\/[^/]+\/workflows\/[^/]/.test(pathname)
}

/** Fixed bottom tab bar (below md). Safe-area aware; pages reserve room via `TAB_BAR_PAD`. */
export function MobileTabBar() {
  const { pathname } = useLocation()
  const repo = useOptionalRepoId()
  const lastRepo = useLastRepo()
  const pending = usePendingKnowledge(repo ?? lastRepo)
  const listRef = useRef<HTMLUListElement>(null)
  const section = navKeyOf(pathname)
  useEffect(() => {
    // Keep the active tab visible in the scrollable bar (instant, so reduced-motion users are unaffected).
    const el = listRef.current?.querySelector<HTMLElement>('[aria-current="page"]')
    el?.scrollIntoView?.({ inline: 'nearest', block: 'nearest' })
  }, [section])
  if (hasOwnMobileChrome(pathname)) return null
  const items = tabBarItems(repo, lastRepo, pending)
  return (
    <nav
      aria-label="Primary"
      data-testid="mobile-tab-bar"
      className="fixed inset-x-0 bottom-0 z-40 border-t bg-background/90 pb-[env(safe-area-inset-bottom)] backdrop-blur-md supports-[backdrop-filter]:bg-background/80 md:hidden"
    >
      <ul ref={listRef} className="mx-auto flex h-14 max-w-md overflow-x-auto overscroll-x-contain [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
        {items.map((item) => {
          const active = item.key === section
          const Icon = item.icon
          return (
            <li key={item.key} className="flex min-w-[3rem] flex-1">
              <Link
                to={item.to}
                aria-current={active ? 'page' : undefined}
                data-testid={`tab-${item.key === 'overview' ? 'repos' : item.key}`}
                className={cn(
                  'relative flex min-h-11 min-w-0 flex-1 flex-col items-center justify-center gap-0.5 px-0.5 text-[10.5px] font-medium outline-none transition-colors focus-visible:bg-muted',
                  active ? 'text-foreground' : 'text-muted-foreground active:bg-muted',
                )}
              >
                {active && <span aria-hidden className="absolute inset-x-6 top-0 h-0.5 rounded-b-full bg-brand" />}
                <span className="relative">
                  <Icon className={cn('size-5', active && 'text-brand')} />
                  {item.badge ? <NavBadge count={item.badge} className="absolute -top-1.5 left-3" /> : null}
                  {item.key === 'toggles' && <TogglesDot className="absolute -top-0.5 -right-1" />}
                </span>
                <span title={item.label} className="max-w-full truncate">{item.label}</span>
              </Link>
            </li>
          )
        })}
      </ul>
    </nav>
  )
}

/** Bottom padding that keeps content clear of the tab bar on mobile. */
export const TAB_BAR_PAD = 'max-md:pb-[calc(3.5rem+env(safe-area-inset-bottom))]'
/** Sticky bars that float above the tab bar on phones: its height (h-14, 3.5rem) plus a 1rem gap. */
export const ABOVE_TAB_BAR = 'max-md:bottom-[calc(4.5rem+env(safe-area-inset-bottom))]'
