import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { ArrowLeftIcon, CheckIcon, MessageCircleIcon, PencilIcon, SparklesIcon, Undo2Icon } from 'lucide-react'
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
import { noteColor, sourceInfo, STATUSES } from '../lib'
import { useMoveIdea } from '../useMove'
import { ActionRow } from './ActionRow'
import { AiCard, type Tool } from './AiCard'
import { BriefSection, type HistoryRequest } from './BriefSection'
import { CostLine } from './CostLine'
import { FilesSection } from './FilesSection'
import { JumpBar } from './JumpBar'
import { LinksSection } from './LinksSection'
import { MaturityStepper } from './MaturityStepper'
import { NotesSection, noteDate } from './NotesSection'
import { TagEditor } from './TagEditor'
import { TicketBanner, TicketRef } from './TicketBanner'
import { ACTION_BTN } from './touch'
import { useUndoableDelete } from './useUndoableDelete'
import '../ideas.css'

function Banner({ tone, children, testId }: { tone: 'violet' | 'blue' | 'amber' | 'muted'; children: ReactNode; testId: string }) {
  const tones = {
    violet: 'border-violet-300 bg-violet-50 dark:border-violet-800/60 dark:bg-violet-950/30',
    blue: 'border-blue-300 bg-blue-50 dark:border-blue-800/60 dark:bg-blue-950/30',
    amber: 'border-amber-300 bg-amber-50 dark:border-amber-800/60 dark:bg-amber-950/30',
    muted: 'bg-muted/50',
  }
  return <div data-testid={testId} className={cn('flex flex-wrap items-center gap-x-3 gap-y-2 rounded-xl border p-3 text-sm', tones[tone])}>{children}</div>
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

/** One idea, in a full-window page (design #976): head with the maturity stepper, tags and cost; at the left Notes, The brief,
 *  Files and sketch and Links; at the right one card with Grill me, Review and Chat. On a phone it is one column and the card
 *  comes last, with a bar under the actions that scrolls to it. */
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
  const [tool, setTool] = useState<Tool>('grill')
  const [notYet, setNotYet] = useState(false)
  const [compare, setCompare] = useState<HistoryRequest>({ n: 0 }) // bumped when the grill's "Compare" opens the brief's history
  const [triage, setTriage] = useState(false)
  const openTriage = useCallback(() => setTriage(true), [])
  const { move } = useMoveIdea(openTriage)
  const listPath = repoPath(repo ?? '', '/ideas')

  useEffect(() => { if (undo.sent) navigate(listPath) }, [undo.sent, navigate, listPath])

  const back = (
    <Link to={listPath} className="inline-flex min-h-11 items-center gap-1.5 self-start text-sm text-muted-foreground underline-offset-2 hover:text-foreground hover:underline">
      <ArrowLeftIcon className="size-4" aria-hidden />Ideas
    </Link>
  )
  const shell = (children: ReactNode) => (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="idea-scope mx-auto flex max-w-[100rem] flex-col gap-4 px-4 py-4 sm:px-6 sm:py-6 max-md:pb-[calc(9rem+env(safe-area-inset-bottom))]">{children}</main>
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

  const m = idea.maturity
  const suggest = idea.ready_suggested && (m === 'spark' || m === 'shaping') && !notYet
  const status = STATUSES.find((s) => s.id === idea.status)?.label ?? idea.status
  const pickTool = (t: Tool) => {
    setTool(t)
    document.getElementById('ai-card')?.scrollIntoView({ block: 'start', behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' })
  }
  const onCompare = (from: number, to: number) => {
    setCompare((c) => ({ n: c.n + 1, from, to }))
    document.getElementById('brief-h')?.scrollIntoView({ block: 'start' })
  }
  const stepTo = (to: Idea['maturity']) => {
    if (to === 'closed') close.mutate('')
    else move(idea, to)
  }

  return shell(
    <>
      {back}
      <header className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between" data-testid="idea-header">
        <div className="flex min-w-0 flex-1 flex-col gap-3">
          <div className="flex items-start gap-3">
            <span aria-hidden data-color={noteColor(idea.tags)} className="paper mt-1.5 size-6 shrink-0 rounded-[2px_2px_8px_2px] border border-foreground/10 md:mt-2" />
            <div className="min-w-0 flex-1"><Title key={idea.title} idea={idea} /></div>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <MaturityStepper idea={idea} onPick={stepTo} disabled={patch.isPending || close.isPending} />
            <label className="inline-flex items-center">
              <span className="sr-only">Status</span>
              <select
                data-testid="status-chip"
                value={idea.status}
                onChange={(e) => patch.mutate({ id: idea.id, body: { status: e.target.value as Idea['status'] } })}
                className={cn('h-8 rounded-full border bg-background px-3 text-sm max-md:h-11', idea.status !== 'active' && 'font-medium')}
                aria-label={`Status: ${status}`}
              >
                {STATUSES.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
              </select>
            </label>
            <TagEditor idea={idea} />
            <CostLine usd={idea.total_cost_usd ?? 0} byKind={idea.cost_by_kind} />
          </div>
          {idea.source_kind !== 'page' && <SourceBanner idea={idea} slug={slug} />}
        </div>
        <ActionRow
          idea={idea}
          busy={close.isPending || reopen.isPending}
          onTriage={openTriage}
          onClose={() => close.mutate('')}
          onReopen={() => reopen.mutate()}
          onDelete={undo.start}
        />
      </header>
      {triage && <TriageDialog idea={idea} open={triage} onOpenChange={setTriage} slug={slug} />}
      <JumpBar active={tool} onPick={pickTool} />
      {(close.error || reopen.error || patch.error) && <p role="alert" className="text-sm text-destructive">{(close.error ?? reopen.error ?? patch.error)?.message}</p>}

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
      {m === 'in_work' && repo && <TicketBanner idea={idea} repo={repo} slug={slug} />}
      {idea.ticket_closed_unmerged && (
        <Banner tone="amber" testId="ticket-closed-banner">
          <p className="min-w-48 flex-1">Ticket <TicketRef n={idea.ticket_number ?? 0} slug={slug} /> was closed without merging. The idea stays In work until you decide.</p>
          <Button type="button" variant="outline" className="h-11" disabled={reopen.isPending} onClick={() => reopen.mutate()}>Reopen idea</Button>
        </Banner>
      )}
      {m === 'closed' && (
        <Banner tone="muted" testId="closed-banner">
          <p className="min-w-48 flex-1"><strong>Closed {noteDate(idea.updated_at).split(',')[0]}.</strong> {idea.closed_reason ? <>{idea.closed_reason}. </> : null}<span className="text-muted-foreground">It stays here and in search.</span></p>
          <Button type="button" variant="outline" className="h-11 max-md:w-full" disabled={reopen.isPending} onClick={() => reopen.mutate()}>Reopen</Button>
        </Banner>
      )}

      <div className="flex flex-col gap-4 lg:grid lg:grid-cols-[minmax(0,1.25fr)_minmax(22.5rem,1fr)] lg:items-start">
        <div className="flex min-w-0 flex-col gap-4">
          <NotesSection idea={idea} />
          <BriefSection idea={idea} historyRequest={compare} />
          <FilesSection idea={idea} />
          <LinksSection idea={idea} />
        </div>
        <AiCard idea={idea} tab={tool} onTab={setTool} onCompare={onCompare} className="lg:sticky lg:top-4 lg:max-h-[calc(100dvh-2rem)] lg:overflow-y-auto" />
      </div>
    </>,
  )
}
