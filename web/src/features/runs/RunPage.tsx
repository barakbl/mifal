// Full-page run view at /r/:repo/runs/:ticket/:seq.
import { Hint } from '@/components/hint'
import { useCallback } from 'react'
import { UsageLimitBanner } from '@/features/board/Banners'
import { useRuntime } from '@/hooks/use-runtime'
import { Link, useNavigate, useParams } from 'react-router'
import { SiteHeader } from '@/components/site-header'
import {
  Breadcrumb, BreadcrumbItem, BreadcrumbLink, BreadcrumbList, BreadcrumbPage, BreadcrumbSeparator,
} from '@/components/ui/breadcrumb'
import { STATUS_META } from '@/components/run-status'
import { usePageTitle } from '@/hooks/use-page-title'
import { TICKET_RE, type RunRecord } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import NotFound from '@/app/NotFound'
import { useRun } from './hooks'
import { RunView } from './RunView'

/** The step a run is at: the running or waiting step while it is live, else its final status. */
export function runTitleState(rec: RunRecord | undefined): string | null {
  if (!rec) return null
  if (rec.status === 'running' || rec.status === 'waiting' || rec.status === 'queued') {
    const live = [...rec.steps].reverse().find((st) => st.status === 'running' || st.status === 'waiting')
    if (live) return live.node_name
  }
  return STATUS_META[rec.status].label
}

const clip = (t: string, n = 60) => (t.length > n ? `${t.slice(0, n - 1)}…` : t)

export default function RunPage() {
  const { ticket = '', seq: seqParam = '' } = useParams()
  const navigate = useNavigate()
  const repo = useRepoId()
  const seq = Number(seqParam)
  const valid = TICKET_RE.test(ticket) && Number.isInteger(seq) && seq > 0
  const onSelectSeq = useCallback((s: number) => navigate(repoPath(repo, `/runs/${ticket}/${s}`)), [navigate, repo, ticket])
  const run = useRun(ticket, seq, valid)
  const runtime = useRuntime()
  const label = ticket === 'explore' ? 'Explorer' : `#${ticket}`
  const issueTitle = run.data?.record.issue?.title
  usePageTitle(valid ? [issueTitle ? `${label} ${clip(issueTitle)}` : label, runTitleState(run.data?.record)] : ['Not found'])
  if (!valid) return <NotFound />
  return (
    <div className="min-h-dvh bg-background">
      <SiteHeader />
      <main className="mx-auto w-full max-w-6xl px-4 py-5 sm:px-6">
        <Breadcrumb className="mb-4">
          <BreadcrumbList>
            <BreadcrumbItem><BreadcrumbLink render={<Link to={repoPath(repo)} />}>Board</BreadcrumbLink></BreadcrumbItem>
            <BreadcrumbSeparator />
            <BreadcrumbItem><Hint text={run.data?.record.issue?.title}><span className="text-muted-foreground">{label}</span></Hint></BreadcrumbItem>
            <BreadcrumbSeparator />
            <BreadcrumbItem><BreadcrumbPage>Run {seq}</BreadcrumbPage></BreadcrumbItem>
          </BreadcrumbList>
        </Breadcrumb>
        <div className="mb-4 empty:hidden"><UsageLimitBanner runtime={runtime.data} /></div>
        <RunView ticket={ticket} seq={seq} onSelectSeq={onSelectSeq} />
      </main>
    </div>
  )
}
