import { useRef } from 'react'
import { Link, useLocation } from 'react-router'
import { headerNav, isNavActive, NavBadge, useLastRepoInfo, useInboxCount, useNavRepo, useTriageCount, usePendingKnowledge } from '@/components/app-nav'
import { useLabOn } from '@/features/lab/toggle'
import { MoreMenu } from '@/components/more-menu'
import { useOverflowCount } from '@/hooks/use-overflow-count'
import { cn } from '@/lib/utils'

const LINK_CLASS = 'relative inline-flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-md px-3 text-sm font-medium outline-none transition-colors focus-visible:ring-3 focus-visible:ring-ring/50'

/**
 * Primary navigation in the desktop header: one row that never wraps. Links that do not fit move, last first, into
 * the More menu (together with the rest of the destinations).
 */
export function AppNav({ className }: { className?: string }) {
  const { pathname } = useLocation()
  const repo = useNavRepo()
  const pending = usePendingKnowledge(repo)
  const last = useLastRepoInfo()
  const inbox = useInboxCount()
  const triage = useTriageCount()
  const lab = useLabOn() === true
  const { primary, more } = headerNav(repo, pending, last, inbox, triage, lab)
  const boxRef = useRef<HTMLElement>(null)
  const measureRef = useRef<HTMLDivElement>(null)
  const fit = useOverflowCount(boxRef, measureRef, primary.map((i) => `${i.id}:${i.label}:${i.badge ?? 0}`).join())
  const shown = primary.slice(0, fit)
  const overflow = primary.slice(fit)
  return (
    <nav ref={boxRef} aria-label="Primary" className={cn('relative flex min-w-0 flex-1 items-center gap-0.5', className)}>
      {shown.map((item) => {
        const active = isNavActive(item, pathname)
        return (
          <Link
            key={item.id}
            to={item.to}
            aria-current={active ? 'page' : undefined}
            data-testid={`nav-${item.id}`}
            data-action={item.action}
            className={cn(LINK_CLASS, active ? 'text-foreground' : 'text-muted-foreground hover:bg-muted hover:text-foreground')}
          >
            {item.label}
            {item.badge ? <NavBadge count={item.badge} /> : null}
            {active && <span aria-hidden className="absolute inset-x-3 -bottom-[11px] h-0.5 rounded-full bg-brand" />}
          </Link>
        )
      })}
      <MoreMenu items={[...overflow, ...more]} pathname={pathname} className="shrink-0" />
      {/* hidden twin of the row: the widths the overflow hook measures (never focusable, never read out) */}
      <div ref={measureRef} aria-hidden inert className="pointer-events-none invisible absolute top-0 left-0 flex h-0 gap-0.5 overflow-hidden whitespace-nowrap">
        {primary.map((item) => (
          <span key={item.id} data-measure="item" className={cn(LINK_CLASS, 'font-medium')}>
            {item.label}
            {/* same size as the real badge, without its test id */}
            {item.badge ? <span className="inline-block h-4 min-w-4 px-1 text-[10px]">{item.badge > 99 ? '99+' : item.badge}</span> : null}
          </span>
        ))}
        <span data-measure="more" className={cn(LINK_CLASS, 'font-medium')}>More<span className="size-3.5" /></span>
      </div>
    </nav>
  )
}
