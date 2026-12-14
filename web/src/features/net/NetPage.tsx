import { useState } from 'react'
import { Link } from 'react-router'
import { ShieldCheckIcon } from 'lucide-react'
import { SiteHeader } from '@/components/site-header'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError, PageHeader } from '@/features/settings/layout'
import { usePageTitle } from '@/hooks/use-page-title'
import { repoPath, useRepoId } from '@/lib/repo'
import { useNets } from './hooks'
import { NetDialog } from './NetDialog'
import { NetNav } from './NetNav'
import { NET_STATE } from './netState'

/** `/r/:repo/net`: the nets of the repo and the "Build safety net" dialog. */
export default function NetPage() {
  const repo = useRepoId()
  const { data: nets, error, refetch, isFetching } = useNets()
  const [open, setOpen] = useState(false)
  usePageTitle(['Safety net', repo])
  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto max-w-3xl px-4 py-8 sm:px-6 sm:py-10">
        <NetNav />
        <PageHeader title="Safety net" description="End-to-end tests of the whole repo, built and kept by mifal.">
          <Button className="max-md:h-11" data-testid="net-build" onClick={() => setOpen(true)}><ShieldCheckIcon /> Build safety net</Button>
        </PageHeader>
        {error ? <LoadError title="Could not load the safety nets" error={error} onRetry={() => void refetch()} retrying={isFetching} testId="net-error" />
          : !nets ? <Skeleton className="h-32 w-full rounded-2xl" data-testid="net-loading" /> : (
        <ul className="grid gap-2" data-testid="net-list">
          {nets.map((n) => (
            <li key={n.issue}>
              <Link to={repoPath(repo, `/net/${n.issue}`)} className="flex min-h-11 items-center justify-between rounded-xl border bg-card px-4 py-2 text-sm hover:bg-muted/50">
                <span className="font-medium">#{n.issue} · {n.scope === 'repo' ? 'Whole repo' : n.scope === 'paths' ? n.paths.join(', ') : n.area}</span>
                <span data-testid={`net-state-${n.issue}`} className={`ml-2 shrink-0 rounded-full px-2.5 py-0.5 text-xs font-medium ${NET_STATE[n.state].tone}`}>{NET_STATE[n.state].label}</span>
              </Link>
            </li>
          ))}
          {nets.length === 0 && <li className="rounded-xl border border-dashed p-6 text-center text-sm text-muted-foreground">No safety net yet.</li>}
        </ul>
        )}
        <NetDialog open={open} onClose={() => setOpen(false)} />
      </main>
    </div>
  )
}
