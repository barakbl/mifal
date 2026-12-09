import { Link, useLocation, useSearchParams } from 'react-router'
import { SiteHeader } from '@/components/site-header'
import { cn } from '@/lib/utils'
import { useTriageCount, useUndoableCount } from './hooks'

function Tab({ to, active, children, testid }: { to: string; active: boolean; children: React.ReactNode; testid: string }) {
  return (
    <Link
      to={to}
      data-testid={testid}
      aria-current={active ? 'page' : undefined}
      className={cn(
        'relative inline-flex min-h-10 items-center gap-1.5 whitespace-nowrap px-3 text-sm font-medium outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring max-md:min-h-11',
        active ? 'text-foreground' : 'text-muted-foreground hover:text-foreground',
      )}
    >
      {children}
      {active && <span aria-hidden className="absolute inset-x-3 -bottom-px h-0.5 rounded-full bg-brand" />}
    </Link>
  )
}

function Count({ n, testid }: { n: number; testid: string }) {
  if (n <= 0) return null
  return <span data-testid={testid} aria-label={`${n}`} className="inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-muted px-1 text-[10px] font-semibold tabular-nums leading-none text-foreground/80">{n > 99 ? '99+' : n}</span>
}

/** Page frame of both triage screens: header, title and the two tabs (Untriaged, Recently triaged with its undoable count). */
export function TriageShell({ title, subtitle, action, children }: { title: string; subtitle: React.ReactNode; action?: React.ReactNode; children: React.ReactNode }) {
  const { pathname } = useLocation()
  const [params] = useSearchParams()
  const repo = params.get('repo') || null
  const untriaged = useTriageCount(repo)
  const undoable = useUndoableCount(repo)
  const q = (extra?: string | null) => {
    const p = new URLSearchParams()
    if (repo) p.set('repo', repo)
    if (extra) p.set('age', extra)
    return p.size ? `?${p.toString()}` : ''
  }
  const recent = pathname.startsWith('/triage/recent')
  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto max-w-4xl px-4 py-8 sm:px-6 sm:py-10">
        <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
          <div className="min-w-0">
            <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
            <p data-testid="triage-subtitle" className="mt-1 text-sm text-muted-foreground">{subtitle}</p>
          </div>
          {action && <div className="shrink-0">{action}</div>}
        </div>
        <nav aria-label="Triage" className="-mx-1 mb-5 flex overflow-x-auto border-b">
          <Tab to={`/triage${q(params.get('age'))}`} active={!recent} testid="triage-tab-list">Untriaged<Count n={untriaged} testid="triage-tab-count" /></Tab>
          <Tab to={`/triage/recent${q()}`} active={recent} testid="triage-tab-recent">Recently triaged<Count n={undoable} testid="recent-tab-count" /></Tab>
        </nav>
        {children}
      </main>
    </div>
  )
}
