import { FactoryIcon, KanbanSquareIcon, SettingsIcon, type LucideIcon } from 'lucide-react'
import { NavLink, useLocation } from 'react-router'
import { cn } from '@/lib/utils'

export interface NavItem {
  to: string
  label: string
  icon: LucideIcon
  end?: boolean
  /** extra path prefixes that count as "inside" this section */
  also?: string[]
}

export const NAV_ITEMS: NavItem[] = [
  { to: '/', label: 'Board', icon: KanbanSquareIcon, end: true, also: ['/runs'] },
  { to: '/factories', label: 'Factories', icon: FactoryIcon, also: ['/f/'] },
  { to: '/settings', label: 'Settings', icon: SettingsIcon },
]

/** True when `pathname` belongs to the nav section (so the editor highlights "Factories"). */
export function isNavActive(item: NavItem, pathname: string): boolean {
  if (item.end ? pathname === item.to : pathname === item.to || pathname.startsWith(item.to + '/')) return true
  return (item.also ?? []).some((p) => pathname.startsWith(p))
}

/** Primary navigation in the desktop header. */
export function AppNav({ className }: { className?: string }) {
  const { pathname } = useLocation()
  return (
    <nav aria-label="Primary" className={cn('flex items-center gap-0.5', className)}>
      {NAV_ITEMS.map((item) => {
        const active = isNavActive(item, pathname)
        return (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.end}
            aria-current={active ? 'page' : undefined}
            data-testid={`nav-${item.label.toLowerCase()}`}
            className={cn(
              'relative inline-flex h-8 items-center rounded-md px-3 text-sm font-medium outline-none transition-colors focus-visible:ring-3 focus-visible:ring-ring/50',
              active ? 'text-foreground' : 'text-muted-foreground hover:bg-muted hover:text-foreground',
            )}
          >
            {item.label}
            {active && <span aria-hidden className="absolute inset-x-3 -bottom-[11px] h-0.5 rounded-full bg-brand" />}
          </NavLink>
        )
      })}
    </nav>
  )
}
