import { useState } from 'react'
import { CheckCircle2Icon, TriangleAlertIcon } from 'lucide-react'
import { Link, useLocation, useParams } from 'react-router'
import { SiteHeader } from '@/components/site-header'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { usePageTitle } from '@/hooks/use-page-title'
import { useCurrentRepo, useRepoId, repoPath } from '@/lib/repo'
import { boardName, queueAfter } from './lib'
import { TriageFlow } from './TriageFlow'
import { useRepoBoards, useRepoTriage } from './useTriage'

function Message({ icon, title, children, testid }: { icon: React.ReactNode; title: string; children: React.ReactNode; testid: string }) {
  return (
    <div data-testid={testid} className="mx-auto flex max-w-md flex-col items-center gap-2 py-16 text-center">
      {icon}
      <h1 className="text-lg font-semibold">{title}</h1>
      <div className="text-sm text-muted-foreground">{children}</div>
    </div>
  )
}

function Loading() {
  return (
    <div role="status" aria-label="Loading ticket" data-testid="triage-loading" className="mx-auto flex w-full max-w-3xl flex-col gap-4">
      <Skeleton className="h-4 w-1/3" />
      <div className="flex flex-col gap-3 rounded-xl border p-5"><Skeleton className="h-3 w-1/2" /><Skeleton className="h-7 w-4/5" /></div>
      <div className="grid grid-cols-3 gap-2">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-11" />)}</div>
      {[0, 1, 2].map((i) => <Skeleton key={i} className="h-14" />)}
    </div>
  )
}

export default function TicketTriagePage() {
  const repo = useRepoId()
  const params = useParams()
  const number = Number(params.number)
  const location = useLocation()
  const queue = (location.state as { queue?: number[] } | null)?.queue ?? null
  const list = useRepoTriage(repo)
  const boards = useRepoBoards(repo)
  const repoName = useCurrentRepo()?.name ?? repo
  const [finished, setFinished] = useState<{ number: number; board: string } | null>(null)
  const ticket = list.data?.items.find((t) => t.number === number)
  usePageTitle(['Triage', Number.isFinite(number) && `#${number}`, ticket?.title])

  const listLink = repoPath(repo, '/triage')
  let body: React.ReactNode
  if (finished && finished.number === number) {
    body = (
      <Message testid="triage-done" title="Queue done" icon={<CheckCircle2Icon className="size-8 text-muted-foreground" aria-hidden />}>
        <p>#{finished.number} went to {boardName(boards.data ?? [], finished.board)}. No more tickets wait for triage.</p>
        <div className="mt-4 flex justify-center gap-2">
          <Button render={<Link to={listLink} />} variant="outline" className="max-md:h-11">Back to the triage list</Button>
        </div>
      </Message>
    )
  } else if (list.isError || boards.isError) {
    const e = list.error ?? boards.error
    body = (
      <Message testid="triage-load-error" title="Could not load the ticket" icon={<TriangleAlertIcon className="size-8 text-destructive" aria-hidden />}>
        <p role="alert">{e instanceof Error ? e.message : 'The server did not answer.'}</p>
        <Button className="mt-4 max-md:h-11" variant="outline" onClick={() => { void list.refetch(); void boards.refetch() }}>Retry</Button>
      </Message>
    )
  } else if (list.isPending || boards.isPending) {
    body = <Loading />
  } else if (!ticket) {
    body = (
      <Message testid="triage-not-found" title="Ticket not found" icon={<TriangleAlertIcon className="size-8 text-muted-foreground" aria-hidden />}>
        <p>#{params.number} is not waiting for triage. It may be triaged already.</p>
        <Button render={<Link to={listLink} />} variant="outline" className="mt-4 max-md:h-11">Back to the triage list</Button>
      </Message>
    )
  } else {
    body = (
      <TriageFlow
        key={ticket.number} repo={repo} repoName={repoName} ticket={ticket} boards={boards.data}
        upNext={queueAfter(list.data.items, ticket.number, queue)} queue={queue}
        onFinished={(board) => setFinished({ number: ticket.number, board })}
      />
    )
  }

  return (
    <div className="flex min-h-dvh flex-col">
      <SiteHeader />
      <main className="flex flex-1 flex-col px-4 pt-5 sm:px-6 sm:pt-8">{body}</main>
    </div>
  )
}
