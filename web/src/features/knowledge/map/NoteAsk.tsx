import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { AlertTriangleIcon, ArrowLeftIcon, CheckIcon, RefreshCwIcon, SendIcon, SparklesIcon, XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { Textarea } from '@/components/ui/textarea'
import { useIsMobile } from '@/hooks/use-mobile'
import { LoadError } from '@/features/settings/layout'
import { cn } from '@/lib/utils'
import { repoPath, useRepoId } from '@/lib/repo'
import type { BrainAskMessage, BrainNoteDetail } from '@/lib/api/types'
import { useAskNote, useBrainAsk, useProposeFix } from '../hooks'
import { NoteMarkdown } from './NoteMarkdown'
import { Diff } from './NoteTabs'
import { lineDiff, money } from './askText'

const SUGGESTIONS = ['Is this still true on main?', 'Which runs relied on it?', 'What code does it cite, and has it changed?']
function Proposal({ m, index, d, noteId }: { m: BrainAskMessage; index: number; d: BrainNoteDetail; noteId: string }) {
  const repo = useRepoId()
  const propose = useProposeFix(noteId)
  const [dismissed, setDismissed] = useState(false)
  if (!m.proposal || dismissed) return null
  return (
    <div className="grid gap-2 rounded-xl border bg-card p-3" data-testid="ask-proposal">
      <div className="flex items-center gap-2 text-sm"><SparklesIcon className="size-4 text-primary" /><strong>Proposed fix</strong><span className="text-xs text-muted-foreground">for this note</span></div>
      {m.proposal.why && <p className="text-sm">{m.proposal.why}</p>}
      <Diff text={lineDiff(d.body_md, m.proposal.body_md)} />
      <div className="flex flex-wrap items-center gap-2">
        {m.proposed ? (
          <>
            <span data-testid="ask-proposed" className="inline-flex items-center gap-1.5 rounded-full bg-emerald-500/15 px-2.5 py-1 text-xs font-medium text-emerald-800 dark:text-emerald-300"><CheckIcon className="size-3.5" />Sent to the pending diff · waits for approval</span>
            <Link to={repoPath(repo, '/knowledge')} className="text-xs font-medium text-primary underline-offset-2 hover:underline">Review it on the Notes tab</Link>
          </>
        ) : (
          <>
            <Button size="sm" className="max-md:h-11" disabled={propose.isPending} onClick={() => propose.mutate(index)}>Propose fix → pending diff</Button>
            <Button size="sm" variant="ghost" className="max-md:h-11" onClick={() => setDismissed(true)}>Dismiss</Button>
          </>
        )}
      </div>
    </div>
  )
}

/** "Ask about this note" (#874): a read-only chat per note. The server keeps the chat and the cost of each answer. */
export function NoteAsk({ d, noteId, onBack, onLink }: { d: BrainNoteDetail; noteId: string; onBack: () => void; onLink: (target: string) => void }) {
  const mobile = useIsMobile()
  const chat = useBrainAsk(noteId)
  const ask = useAskNote(noteId)
  const [draft, setDraft] = useState('')
  const [failed, setFailed] = useState<{ q: string; message: string } | null>(null)
  const log = useRef<HTMLDivElement>(null)
  const messages = chat.data?.messages ?? []
  const asking = ask.isPending
  const send = (q: string) => {
    const question = q.trim()
    if (!question || asking) return
    setFailed(null)
    setDraft('')
    ask.mutate(question, { onError: (e) => setFailed({ q: question, message: e instanceof Error ? e.message : 'The assistant could not answer.' }) })
  }
  const shown = asking ? ask.variables : failed?.q
  useEffect(() => { log.current?.scrollTo?.({ top: log.current.scrollHeight }) }, [messages.length, asking, failed])
  const n = d.note
  const title = n.title.length > 60 ? `${n.title.slice(0, 58)}…` : n.title
  return (
    <aside aria-label="Ask about this note" data-testid="note-ask" className="flex h-[calc(88dvh-4rem)] min-h-0 flex-col gap-3 md:h-[calc(100dvh-4.75rem)]">
      <header className="flex items-start justify-between gap-2">
        <div className="grid gap-0.5">
          <strong className="inline-flex items-center gap-1.5 text-base"><SparklesIcon className="size-4 text-primary" />Ask about this note</strong>
          <span className="text-xs text-muted-foreground">Read-only · chats are kept with this note</span>
        </div>
        <Button variant="ghost" size="icon" className="max-md:size-11" aria-label="Close Ask" onClick={onBack}>{mobile ? <ArrowLeftIcon /> : <XIcon />}</Button>
      </header>
      <div ref={log} role="log" aria-live="polite" data-testid="ask-log" className="min-h-0 flex-1 overflow-y-auto overflow-x-hidden">
        {chat.isPending && !shown ? (
          <div role="status" aria-label="Loading the chat" className="grid gap-2"><Skeleton className="h-10 w-2/3" /><Skeleton className="ml-auto h-10 w-1/2" /></div>
        ) : chat.isError && !shown ? (
          <LoadError title="Could not load the chat" error={chat.error} onRetry={() => void chat.refetch()} retrying={chat.isFetching} testId="ask-load-error" />
        ) : messages.length === 0 && !shown ? (
          <div data-testid="ask-empty" className="grid justify-items-center gap-2 px-1 py-6 text-center">
            <span className="grid size-12 place-items-center rounded-full bg-primary/10 text-primary"><SparklesIcon className="size-6" /></span>
            <h3 className="text-base font-semibold">Ask about “{title}”</h3>
            <p className="text-sm text-muted-foreground">The agent has the note, its {n.sources.length} source run{n.sources.length === 1 ? '' : 's'}, its usage and the {d.paths.length} code file{d.paths.length === 1 ? '' : 's'} it cites. It reads only; a fix it proposes goes to the pending diff.</p>
            <div className="mt-1 flex flex-wrap justify-center gap-2">
              {SUGGESTIONS.map((s) => <button key={s} type="button" onClick={() => send(s)} className="rounded-full border px-3 py-1.5 text-left text-sm hover:bg-muted max-md:min-h-11">{s}</button>)}
            </div>
          </div>
        ) : (
          <ol className="grid gap-3">
            {messages.map((m, i) => (
              <li key={i} className={cn('grid gap-2', m.role === 'user' && 'justify-items-end')}>
                {m.role === 'user' ? (
                  <div className="max-w-[85%] whitespace-pre-wrap break-words rounded-2xl rounded-br-sm bg-primary px-3 py-2 text-sm text-primary-foreground" data-testid="ask-user">{m.content}</div>
                ) : (
                  <>
                    <div className="max-w-full break-words rounded-2xl rounded-bl-sm border bg-card px-3 py-2" data-testid="ask-answer"><NoteMarkdown text={m.content} onLink={onLink} /></div>
                    <Proposal m={m} index={i} d={d} noteId={noteId} />
                    <span data-testid="ask-cost" className="inline-flex items-center gap-1 text-xs text-muted-foreground"><SparklesIcon className="size-3" />Answer cost {money(m.cost_usd)}</span>
                  </>
                )}
              </li>
            ))}
            {shown && <li className="grid justify-items-end"><div className="max-w-[85%] whitespace-pre-wrap break-words rounded-2xl rounded-br-sm bg-primary px-3 py-2 text-sm text-primary-foreground" data-testid="ask-user">{shown}</div></li>}
            {asking && (
              <li aria-busy="true" data-testid="ask-typing" className="flex items-center gap-2 rounded-2xl rounded-bl-sm border bg-card px-3 py-2 text-xs text-muted-foreground">
                <span className="flex gap-1" aria-hidden><i className="size-1.5 animate-bounce rounded-full bg-muted-foreground" /><i className="size-1.5 animate-bounce rounded-full bg-muted-foreground [animation-delay:150ms]" /><i className="size-1.5 animate-bounce rounded-full bg-muted-foreground [animation-delay:300ms]" /></span>
                Reading the note, {d.paths[0] ?? 'its sources'} and the step logs…
              </li>
            )}
            {failed && !asking && (
              <li><div role="alert" data-testid="ask-error" className="flex gap-2 rounded-2xl rounded-bl-sm border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm">
                <AlertTriangleIcon className="mt-0.5 size-4 shrink-0 text-destructive" />
                <div className="grid gap-2"><span className="break-words">{failed.message}</span>
                  <div><Button size="sm" variant="outline" className="max-md:h-11" onClick={() => send(failed.q)}><RefreshCwIcon />Retry</Button></div>
                </div>
              </div></li>
            )}
          </ol>
        )}
      </div>
      <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); send(draft) }}>
        <label className="sr-only" htmlFor="ask-input">Your question</label>
        <Textarea id="ask-input" rows={2} value={draft} disabled={asking} maxLength={2000} placeholder="Ask about this note…" className="min-h-0 resize-none"
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(draft) } }} />
        <Button type="submit" size="icon" aria-label="Send" className="max-md:size-11" disabled={asking || !draft.trim()}><SendIcon /></Button>
      </form>
      <p className="text-xs text-muted-foreground" data-testid="ask-foot">{messages.length ? `This chat so far: ${money(chat.data?.total_cost_usd)}` : 'Each answer shows its cost'}</p>
    </aside>
  )
}
