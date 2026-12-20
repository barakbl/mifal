import { useEffect, useState } from 'react'
import { ArrowLeftIcon, CheckIcon, MessageCircleIcon, PencilIcon, SparklesIcon, TicketIcon, Undo2Icon } from 'lucide-react'
import { Link, useNavigate, useParams } from 'react-router'
import { SiteHeader } from '@/components/site-header'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError } from '@/features/settings/layout'
import { useAutoFocus } from '@/hooks/use-mobile'
import { usePageTitle } from '@/hooks/use-page-title'
import { HttpError } from '@/lib/api/client'
import type { Idea } from '@/lib/api/types'
import { repoPath, useCurrentRepo, useOptionalRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { TriageDialog } from '../triage/TriageDialog'
import { useCloseIdea, useDeleteIdea, useIdea, usePatchIdea, useReopenIdea } from '../hooks'
import { maturityLabel, sourceInfo, STATUSES } from '../lib'
import { ChatPanel } from '../ai/ChatPanel'
import { GrillPanel } from '../ai/GrillPanel'
import { ReviewPanel } from '../ai/ReviewPanel'
import { ActionRow } from './ActionRow'
import { BriefSection } from './BriefSection'
import { CostLine } from './CostLine'
import { FilesSection } from './FilesSection'
import { JumpBar, type Tool } from './JumpBar'

import { LinksSection } from './LinksSection'
import { NotesSection } from './NotesSection'
import { SketchSection } from './SketchSection'
import { ACTION_BTN } from './touch'
import { useUndoableDelete } from './useUndoableDelete'

const CHIP: Record<Idea['maturity'], string> = {
  spark: 'bg-amber-100 text-amber-900 dark:bg-amber-950/50 dark:text-amber-100',
  shaping: 'bg-sky-100 text-sky-900 dark:bg-sky-950/50 dark:text-sky-100',
  ready: 'bg-violet-100 text-violet-900 dark:bg-violet-950/50 dark:text-violet-100',
  in_work: 'bg-blue-100 text-blue-900 dark:bg-blue-950/50 dark:text-blue-100',
  closed: 'bg-muted text-muted-foreground',
}

function Banner({ tone, children, testId }: { tone: 'violet' | 'blue' | 'amber' | 'muted'; children: React.ReactNode; testId: string }) {
  const tones = {
    violet: 'border-violet-300 bg-violet-50 dark:border-violet-800/60 dark:bg-violet-950/30',
    blue: 'border-blue-300 bg-blue-50 dark:border-blue-800/60 dark:bg-blue-950/30',
    amber: 'border-amber-300 bg-amber-50 dark:border-amber-800/60 dark:bg-amber-950/30',
    muted: 'bg-muted/50',
  }
  return <div data-testid={testId} className={cn('flex flex-wrap items-center gap-x-3 gap-y-2 rounded-xl border p-3 text-sm', tones[tone])}>{children}</div>
}

function TicketRef({ n, slug, prefix = '' }: { n: number; slug?: string; prefix?: string }) {
  return slug
    ? <a href={`https://github.com/${slug}/issues/${n}`} target="_blank" rel="noreferrer noopener" className="font-semibold underline underline-offset-2">{prefix}#{n}</a>
    : <span className="font-semibold">{prefix}#{n}</span>
}

/** Where the idea came from: the channel, its detail (a run links to its ticket) and one line on what that means. */
function SourceBanner({ idea, slug }: { idea: Idea; slug?: string }) {
  const { where, detail, explain, runNumber } = sourceInfo(idea)
  return (
    <div data-testid="idea-source" className="flex items-start gap-2.5 rounded-xl border bg-muted/40 p-3 text-sm">
      <MessageCircleIcon className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />
      <div className="min-w-0">
        <p className="break-words">
          <strong>Captured from {where}</strong>
          {detail && <> · {runNumber !== null ? <>{detail.split(`run #${runNumber}`)[0]}<TicketRef n={runNumber} slug={slug} prefix="run " />{detail.split(`run #${runNumber}`).slice(1).join(`run #${runNumber}`)}</> : detail}</>}
        </p>
        <p className="text-muted-foreground">{explain}</p>
      </div>
    </div>
  )
}

function Title({ idea }: { idea: Idea }) {
  const patch = usePatchIdea()
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState(idea.title)
  const autoFocusOk = useAutoFocus() // on a phone it would open the keyboard on top of the page
  if (!editing) {
    return (
      <div className="flex items-start gap-2">
        <h1 data-testid="idea-title" className="min-w-0 flex-1 text-2xl leading-tight font-semibold tracking-tight break-words md:text-3xl">{idea.title}</h1>
        <Button type="button" variant="ghost" className="size-11 shrink-0 md:size-9" aria-label="Rename the idea" onClick={() => { setText(idea.title); setEditing(true) }}><PencilIcon aria-hidden /></Button>
      </div>
    )
  }
  const done = () => { if (text.trim() && text.trim() !== idea.title) patch.mutate({ id: idea.id, body: { title: text.trim() } }); setEditing(false) }
  return (
    <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); done() }}>
      <Input autoFocus={autoFocusOk} value={text} maxLength={200} onChange={(e) => setText(e.target.value)} aria-label="Title" className="h-11 flex-1 text-base" />
      <Button type="submit" className="h-11"><CheckIcon aria-hidden />Save</Button>
    </form>
  )
}

/** One idea, in a full-window page: header, actions, the AI jump bar, then notes, the brief, files, sketch and links. */
export default function IdeaDetailPage() {
  const params = useParams()
  const id = Number(params.id)
  const repo = useOptionalRepoId()
  const slug = useCurrentRepo()?.github ?? undefined
  const navigate = useNavigate()
  const { data: idea, error, isLoading, isFetching, refetch } = useIdea(id)
  usePageTitle([idea?.title ?? 'Idea', repo])
  const patch = usePatchIdea()
  const close = useCloseIdea(id)
  const reopen = useReopenIdea(id)
  const del = useDeleteIdea()
  const undo = useUndoableDelete(() => del.mutate(id))
  const [tool, setTool] = useState<Tool | null>(null)
  const [notYet, setNotYet] = useState(false)
  const [compare, setCompare] = useState(0) // bumped when the grill's "Compare" opens the brief's history
  const [triage, setTriage] = useState(false)
  const listPath = repoPath(repo ?? '', '/ideas')

  useEffect(() => { if (undo.sent) navigate(listPath) }, [undo.sent, navigate, listPath])

  const back = (
    <Link to={listPath} className="inline-flex min-h-11 items-center gap-1.5 text-sm text-muted-foreground underline-offset-2 hover:text-foreground hover:underline">
      <ArrowLeftIcon className="size-4" aria-hidden />Ideas
    </Link>
  )
  const shell = (children: React.ReactNode) => (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto flex max-w-6xl flex-col gap-4 px-4 py-4 sm:px-6 sm:py-6 max-md:pb-[calc(9rem+env(safe-area-inset-bottom))]">{children}</main>
    </div>
  )

  if (isLoading) return shell(<div className="space-y-3" aria-busy="true" aria-label="Loading the idea"><Skeleton className="h-10 w-2/3" /><Skeleton className="h-11 w-full" /><Skeleton className="h-48 w-full" /></div>)
  if (error instanceof HttpError && error.status === 404) {
    return shell(<>{back}<p data-testid="idea-missing" role="alert" className="rounded-xl border border-dashed p-6 text-center text-sm">No idea #{id} here. It may have been deleted.</p></>)
  }
  if (error || !idea) return shell(<>{back}<LoadError title="Could not load the idea" error={error} onRetry={() => void refetch()} retrying={isFetching} testId="idea-error" /></>)

  if (undo.pending) {
    return shell(
      <>
        {back}
        <div role="status" data-testid="deleted-bar" className="flex flex-col gap-3 rounded-xl border bg-muted/50 p-4 sm:flex-row sm:items-center">
          <p className="flex-1 text-sm">Deleted “{idea.title}”. It goes for good in a few seconds, with its notes, brief and files.</p>
          <Button type="button" className={ACTION_BTN} onClick={undo.undo}><Undo2Icon aria-hidden />Undo</Button>
        </div>
      </>,
    )
  }

  const ticket = idea.ticket_numbers?.length ? idea.ticket_numbers : idea.ticket_number != null ? [idea.ticket_number] : []
  const m = idea.maturity
  const suggest = idea.ready_suggested && (m === 'spark' || m === 'shaping') && !notYet
  const status = STATUSES.find((s) => s.id === idea.status)?.label ?? idea.status

  return shell(
    <>
      {back}
      <header className="flex flex-col gap-2" data-testid="idea-header">
        <Title key={idea.title} idea={idea} />
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span data-testid="maturity-chip" className={cn('rounded-full px-2.5 py-0.5 text-xs font-medium', CHIP[m])}>{maturityLabel(m)}</span>
          <label className="inline-flex items-center">
            <span className="sr-only">Status</span>
            <select
              data-testid="status-chip"
              value={idea.status}
              onChange={(e) => patch.mutate({ id: idea.id, body: { status: e.target.value as Idea['status'] } })}
              className={cn('h-7 rounded-full border bg-background px-2 text-xs max-md:h-11 max-md:px-3 max-md:text-sm', idea.status !== 'active' && 'font-medium')}
              aria-label={`Status: ${status}`}
            >
              {STATUSES.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
            </select>
          </label>
          {idea.tags.length > 0 && (
            <ul aria-label="Tags" className="flex flex-wrap gap-x-2 text-xs text-muted-foreground">{idea.tags.map((t) => <li key={t}>#{t}</li>)}</ul>
          )}
        </div>
        <SourceBanner idea={idea} slug={slug} />
      </header>

      {suggest && (
        <Banner tone="violet" testId="ready-banner">
          <SparklesIcon className="size-4 shrink-0 text-violet-600" aria-hidden />
          <p className="min-w-48 flex-1"><strong>This looks Ready.</strong> The brief is in place. <span className="text-muted-foreground">You confirm it; nothing moves by itself.</span></p>
          <span className="flex gap-2">
            <Button type="button" className="h-11" disabled={patch.isPending} onClick={() => patch.mutate({ id: idea.id, body: { maturity: 'ready' } })}>Mark Ready</Button>
            <Button type="button" variant="ghost" className="h-11" onClick={() => setNotYet(true)}>Not yet</Button>
          </span>
        </Banner>
      )}
      {m === 'in_work' && ticket.length > 0 && (
        <Banner tone="blue" testId="ticket-banner">
          <TicketIcon className="size-4 shrink-0 text-blue-600" aria-hidden />
          <p className="min-w-48 flex-1">
            <strong>In work → </strong>
            {ticket.length > 1 ? <>split into {ticket.length} tickets: </> : null}
            {ticket.map((n, i) => <span key={n}>{i > 0 && ', '}<TicketRef n={n} slug={slug} /></span>)}
            {idea.ticket_state && <span className="text-muted-foreground"> · #{ticket[0]} is {idea.ticket_state}</span>}
          </p>
        </Banner>
      )}
      {idea.ticket_closed_unmerged && (
        <Banner tone="amber" testId="ticket-closed-banner">
          <p className="min-w-48 flex-1">Ticket #{idea.ticket_number} was closed without merging. The idea stays In work until you decide.</p>
          <Button type="button" variant="outline" className="h-11" disabled={reopen.isPending} onClick={() => reopen.mutate()}>Reopen idea</Button>
        </Banner>
      )}
      {m === 'closed' && (
        <Banner tone="muted" testId="closed-banner">
          <p className="min-w-48 flex-1"><strong>Closed.</strong> {idea.closed_reason ? <>{idea.closed_reason}. </> : null}<span className="text-muted-foreground">It stays here and in search.</span></p>
        </Banner>
      )}

      <ActionRow
        idea={idea}
        busy={close.isPending || reopen.isPending}
        onTriage={() => setTriage(true)}
        onClose={() => close.mutate('')}
        onReopen={() => reopen.mutate()}
        onDelete={undo.start}
      />
      {triage && <TriageDialog idea={idea} open={triage} onOpenChange={setTriage} slug={slug} />}
      <JumpBar active={tool} onPick={setTool} />
      {tool === 'grill' && <GrillPanel idea={idea} onClose={() => setTool(null)} onCompare={() => setCompare((n) => n + 1)} />}
      {tool === 'review' && <ReviewPanel idea={idea} onClose={() => setTool(null)} />}
      {tool === 'chat' && <ChatPanel idea={idea} onClose={() => setTool(null)} />}
      {(close.error || reopen.error || patch.error) && <p role="alert" className="text-sm text-destructive">{(close.error ?? reopen.error ?? patch.error)?.message}</p>}

      <div className="flex flex-col gap-6 lg:grid lg:grid-cols-2 lg:items-start">
        <div className="contents lg:flex lg:min-w-0 lg:flex-col lg:gap-6">
          <NotesSection idea={idea} className="max-lg:order-1" />
          <BriefSection idea={idea} className="max-lg:order-2" historyRequest={compare} />
          <LinksSection idea={idea} className="max-lg:order-5" />
        </div>
        <div className="contents lg:flex lg:min-w-0 lg:flex-col lg:gap-6">
          <FilesSection idea={idea} className="max-lg:order-3" />
          <SketchSection idea={idea} className="max-lg:order-4" />
          <div className="max-lg:order-6"><CostLine usd={idea.total_cost_usd ?? 0} byKind={idea.cost_by_kind} /></div>
        </div>
      </div>
    </>,
  )
}
