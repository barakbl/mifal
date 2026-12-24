import { ChevronDownIcon } from 'lucide-react'
import { Link } from 'react-router'
import { isNavActive, moreSections, NavBadge, TogglesDot, type NavDestination } from '@/components/app-nav'
import { useNewFeatureCount } from '@/features/toggles/useFeature'
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuGroup, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { cn } from '@/lib/utils'

/** True when something inside More wants attention: a pending count, or a new toggle. */
export function useMoreDot(items: NavDestination[]): boolean {
  const newToggles = useNewFeatureCount()
  return items.some((i) => (i.badge ?? 0) > 0 || (i.id === 'toggles' && newToggles > 0))
}

/** A small dot on the More trigger: an item inside the menu has a badge or news. */
export function MoreDot({ className }: { className?: string }) {
  return <span data-testid="more-dot" aria-hidden className={cn('inline-block size-2 rounded-full bg-brand', className)} />
}

/**
 * The desktop "More" menu: Radix-style keyboard behaviour from base-ui (open with Enter/Space/ArrowDown, arrows move,
 * Enter chooses, Esc closes and focus returns to the trigger). Items are links; the current page has `aria-current`.
 */
export function MoreMenu({ items, pathname, className }: { items: NavDestination[]; pathname: string; className?: string }) {
  const dot = useMoreDot(items)
  const active = items.some((i) => isNavActive(i, pathname))
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        data-testid="nav-more"
        data-active={active ? '' : undefined}
        aria-current={active ? 'true' : undefined}
        aria-label={dot ? 'More, has new items' : undefined}
        className={cn(
          'relative inline-flex h-8 items-center gap-1 whitespace-nowrap rounded-md px-3 text-sm font-medium outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 aria-expanded:bg-muted aria-expanded:text-foreground',
          active ? 'text-foreground' : 'text-muted-foreground',
          className,
        )}
      >
        More
        <ChevronDownIcon className="size-3.5" aria-hidden />
        {dot && <MoreDot className="absolute -top-0.5 -right-0.5" />}
        {active && <span aria-hidden className="absolute inset-x-3 -bottom-[11px] h-0.5 rounded-full bg-brand" />}
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-56" data-testid="more-menu">
        {moreSections(items).map((section, i) => (
          <DropdownMenuGroup key={section.group ?? 'main'}>
            {i > 0 && <DropdownMenuSeparator />}
            {section.label && <DropdownMenuLabel>{section.label}</DropdownMenuLabel>}
            {section.items.map((item) => {
              const current = isNavActive(item, pathname)
              const Icon = item.icon
              return (
                <DropdownMenuItem
                  key={item.id}
                  render={<Link to={item.to} />}
                  aria-current={current ? 'page' : undefined}
                  data-testid={`nav-${item.id}`}
                  data-action={item.action}
                  className={cn('gap-2 py-1.5', current && 'font-medium text-foreground')}
                >
                  <Icon className={cn('text-muted-foreground', current && 'text-brand')} aria-hidden />
                  <span className="min-w-0 flex-1 truncate">{item.label}</span>
                  {item.badge ? <NavBadge count={item.badge} /> : null}
                  {item.id === 'toggles' && <TogglesDot />}
                </DropdownMenuItem>
              )
            })}
          </DropdownMenuGroup>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
