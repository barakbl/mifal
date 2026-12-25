import { useState } from 'react'
import { Link } from 'react-router'
import { isNavActive, moreSections, NavBadge, TogglesDot, type NavDestination } from '@/components/app-nav'
import { MoreDot, useMoreDot } from '@/components/more-menu'
import { useDismiss } from '@/components/ui/use-dismiss'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle, SheetTrigger } from '@/components/ui/sheet'
import { EllipsisIcon, SearchIcon } from 'lucide-react'
import { useCommandStore } from '@/app/commands'
import { RuntimeSheetRow } from '@/components/runtime-pill'
import { useCurrentRepo, useOptionalRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'

/**
 * The phone's fifth tab: "More" opens a bottom sheet with the rest of the destinations (same order as the desktop
 * menu). Highlighted while the current page is inside it. Choosing an item closes the sheet; closing returns focus
 * to the tab.
 */
export function MoreSheet({ items, pathname, tabClass, activeClass }: { items: NavDestination[]; pathname: string; tabClass: string; activeClass: string }) {
  const [open, setOpen] = useState(false)
  // a fold, an unfold or a turn closes the sheet (the tab bar is gone or moved); the trigger is the tab itself
  const dismissed = useDismiss({ open, onOpenChange: (o: boolean) => setOpen(o) })
  const dot = useMoreDot(items)
  const active = items.some((i) => isNavActive(i, pathname))
  // the runtime row is for a repo whose folder is there (as the header's pill); /dashboard?repo= has no repo in the path
  const repo = useOptionalRepoId()
  const showRuntime = useCurrentRepo()?.state === 'ok' && repo != null
  return (
    <Sheet open={dismissed.open} onOpenChange={dismissed.onOpenChange}>
      <SheetTrigger
        data-testid="tab-more"
        aria-label={dot ? 'More, has new items' : undefined}
        aria-haspopup="dialog"
        aria-current={active ? 'true' : undefined}
        className={cn(tabClass, active && activeClass)}
      >
        {active && <span aria-hidden className="absolute inset-x-6 top-0 h-0.5 rounded-b-full bg-brand" />}
        <span className="relative">
          <EllipsisIcon className={cn('size-5', active && 'text-brand')} aria-hidden />
          {dot && <MoreDot className="absolute -top-0.5 -right-1" />}
        </span>
        <span className="max-w-full truncate">More</span>
      </SheetTrigger>
      <SheetContent side="bottom" data-testid="more-sheet" className="max-h-[85dvh] gap-0 rounded-t-2xl pb-[var(--safe-bottom)]">
        <SheetHeader>
          <SheetTitle>More</SheetTitle>
          <SheetDescription className="sr-only">Other places in mifal</SheetDescription>
        </SheetHeader>
        <nav aria-label="More" className="flex min-h-0 flex-1 flex-col overflow-y-auto overscroll-contain px-2 pb-3">
          <button
            type="button"
            data-testid="sheet-search"
            onClick={() => {
              setOpen(false)
              useCommandStore.getState().setOpen(true)
            }}
            className="flex min-h-11 items-center gap-3 rounded-lg px-3 text-left text-sm font-medium text-foreground/80 outline-none transition-colors active:bg-muted focus-visible:bg-muted"
          >
            <SearchIcon className="size-5 text-muted-foreground" aria-hidden />
            <span className="min-w-0 flex-1 truncate">Search</span>
          </button>
          {showRuntime && <RuntimeSheetRow onNavigate={() => setOpen(false)} />}
          {moreSections(items).map((section, i) => (
            <div key={section.group ?? 'main'} role="group" aria-label={section.label ?? undefined} className={cn(i > 0 && 'mt-1 border-t pt-1')}>
              {section.label && <p className="px-3 pt-2 pb-1 text-xs font-medium text-muted-foreground">{section.label}</p>}
              {section.items.map((item) => {
                const current = isNavActive(item, pathname)
                const Icon = item.icon
                return (
                  <Link
                    key={item.id}
                    to={item.to}
                    onClick={() => setOpen(false)}
                    aria-current={current ? 'page' : undefined}
                    data-testid={`sheet-${item.id}`}
                    data-action={item.action}
                    className={cn(
                      'flex min-h-11 items-center gap-3 rounded-lg px-3 text-sm font-medium outline-none transition-colors active:bg-muted focus-visible:bg-muted',
                      current ? 'bg-muted/60 text-foreground' : 'text-foreground/80',
                    )}
                  >
                    <Icon className={cn('size-5 text-muted-foreground', current && 'text-brand')} aria-hidden />
                    <span className="min-w-0 flex-1 truncate">{item.label}</span>
                    {item.badge ? <NavBadge count={item.badge} /> : null}
                    {item.id === 'toggles' && <TogglesDot />}
                  </Link>
                )
              })}
            </div>
          ))}
        </nav>
      </SheetContent>
    </Sheet>
  )
}
