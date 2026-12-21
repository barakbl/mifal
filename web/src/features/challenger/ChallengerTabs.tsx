import { Link } from 'react-router'
import { repoPath } from '@/lib/repo'
import { cn } from '@/lib/utils'

const TAB = 'inline-flex min-h-11 items-center rounded-full border px-3 text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50 sm:min-h-8'
const TABS = [['board', 'Board', '/challenger'], ['rulings', 'Rulings', '/challenger/rulings'], ['budget', 'Budget', '/challenger/budget']] as const

/** Board / Rulings / Budget: the pages of the Challenger. */
export function ChallengerTabs({ repo, current }: { repo: string; current: (typeof TABS)[number][0] }) {
  return (
    <nav aria-label="Challenger pages" className="flex gap-1.5" data-testid="challenger-tabs">
      {TABS.map(([key, label, path]) => (
        <Link key={key} to={repoPath(repo, path)} aria-current={current === key ? 'page' : undefined} data-testid={`tab-${key}`}
          className={cn(TAB, current === key && 'border-primary bg-primary text-primary-foreground')}>{label}</Link>
      ))}
    </nav>
  )
}
