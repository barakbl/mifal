import { Link } from 'react-router'
import { repoPath } from '@/lib/repo'
import { cn } from '@/lib/utils'

const TAB = 'relative inline-flex min-h-11 items-center px-3 text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50 sm:min-h-10'
const TABS = [['board', 'Board', '/challenger'], ['rulings', 'Rulings', '/challenger/rulings'], ['budget', 'Budget', '/challenger/budget']] as const

/** Board / Rulings / Budget: the pages of the Challenger, as underlined tabs (#1312 D2). */
export function ChallengerTabs({ repo, current }: { repo: string; current: (typeof TABS)[number][0] }) {
  return (
    <nav aria-label="Challenger pages" className="-mx-4 flex gap-1 overflow-x-auto border-b px-4 sm:mx-0 sm:px-0" data-testid="challenger-tabs">
      {TABS.map(([key, label, path]) => (
        <Link
          key={key} to={repoPath(repo, path)} aria-current={current === key ? 'page' : undefined} data-testid={`tab-${key}`}
          className={cn(TAB, current === key ? 'font-medium text-foreground after:absolute after:inset-x-2 after:-bottom-px after:h-0.5 after:rounded-full after:bg-primary after:content-[""]' : 'text-muted-foreground hover:text-foreground')}
        >{label}</Link>
      ))}
    </nav>
  )
}
