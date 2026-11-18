// Full-page run view at /runs/:ticket/:seq.
import { useCallback } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { SiteHeader } from '@/components/site-header'
import {
  Breadcrumb, BreadcrumbItem, BreadcrumbLink, BreadcrumbList, BreadcrumbPage, BreadcrumbSeparator,
} from '@/components/ui/breadcrumb'
import { TICKET_RE } from '@/lib/api/types'
import NotFound from '@/app/NotFound'
import { useRun } from './hooks'
import { RunView } from './RunView'

export default function RunPage() {
  const { ticket = '', seq: seqParam = '' } = useParams()
  const navigate = useNavigate()
  const seq = Number(seqParam)
  const valid = TICKET_RE.test(ticket) && Number.isInteger(seq) && seq > 0
  const onSelectSeq = useCallback((s: number) => navigate(`/runs/${ticket}/${s}`), [navigate, ticket])
  const run = useRun(ticket, seq, valid)
  if (!valid) return <NotFound />
  const label = ticket === 'explore' ? 'Explorer' : `#${ticket}`
  return (
    <div className="min-h-dvh bg-background">
      <SiteHeader wide />
      <main className="mx-auto w-full max-w-6xl px-4 py-5 sm:px-6">
        <Breadcrumb className="mb-4">
          <BreadcrumbList>
            <BreadcrumbItem><BreadcrumbLink render={<Link to="/" />}>Board</BreadcrumbLink></BreadcrumbItem>
            <BreadcrumbSeparator />
            <BreadcrumbItem><span className="text-muted-foreground" title={run.data?.record.issue?.title}>{label}</span></BreadcrumbItem>
            <BreadcrumbSeparator />
            <BreadcrumbItem><BreadcrumbPage>Run {seq}</BreadcrumbPage></BreadcrumbItem>
          </BreadcrumbList>
        </Breadcrumb>
        <RunView ticket={ticket} seq={seq} onSelectSeq={onSelectSeq} />
      </main>
    </div>
  )
}
