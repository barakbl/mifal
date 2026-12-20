import { useEffect, useRef, useState } from 'react'
import { SendIcon, TriangleAlertIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import type { Idea, IdeaChatMessage, IdeaChatProposal } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { ACTION_BTN } from '../detail/touch'
import { diffLines } from '../detail/briefDiff'
import { AiSurface } from './AiSurface'
import { approx, DEFAULT_ESTIMATES, usd } from './format'
import { useDecideProposal, useEstimates, useIdeaChat, useSendChat } from './hooks'

/** The edit the chat proposes: the old and new text of one section as a diff. Accept writes it as a new brief version;
 *  Reject leaves the brief as it is. Until one of them is clicked, nothing changed. */
function ProposalCard({ p, next, busy, onDecide }: { p: IdeaChatProposal; next: number; busy: boolean; onDecide: (v: 'accept' | 'reject') => void }) {
  const lines = diffLines(p.before, p.after).filter((l) => l.kind !== 'same')
  return (
    <div data-testid="proposal" data-state={p.state} className="mt-2 rounded-xl border bg-card p-3">
      <p className="mb-2 text-xs font-medium text-muted-foreground">Proposed edit · {p.section}</p>
      <div aria-label={`Changes to ${p.section}`} className="rounded-lg border bg-background p-2 font-mono text-xs leading-relaxed">
        {lines.map((l, i) => (
          <p key={i} data-diff={l.kind} className={cn('px-1 break-words whitespace-pre-wrap', l.kind === 'add' ? 'bg-emerald-100 text-emerald-950 dark:bg-emerald-950/50 dark:text-emerald-100' : 'bg-red-100 text-red-950 dark:bg-red-950/50 dark:text-red-100')}>
            {l.kind === 'add' ? '+ ' : '- '}{l.text}
          </p>
        ))}
      </div>
      {p.state === 'pending' ? (
        <div className="mt-3 flex flex-wrap justify-end gap-2">
          <Button type="button" variant="outline" className={ACTION_BTN} disabled={busy} onClick={() => onDecide('reject')}>Reject</Button>
          <Button type="button" className={ACTION_BTN} disabled={busy} onClick={() => onDecide('accept')}>Accept as v{next}</Button>
        </div>
      ) : (
        <p role="status" className="mt-2 text-xs text-muted-foreground">{p.state === 'accepted' ? `Edit accepted · brief is now v${p.version ?? next}` : 'Edit rejected · the brief is unchanged'}</p>
      )}
    </div>
  )
}

function Bubble({ m, next, busy, onDecide }: { m: IdeaChatMessage; next: number; busy: boolean; onDecide: (id: number, v: 'accept' | 'reject') => void }) {
  const mine = m.role === 'user'
  return (
    <li className={cn('flex flex-col', mine ? 'items-end' : 'items-start')} data-role={m.role}>
      <div className={cn('max-w-[92%] rounded-2xl px-3 py-2 text-sm break-words whitespace-pre-wrap', mine ? 'bg-primary text-primary-foreground' : 'bg-muted')}>{m.text}</div>
      {!mine && m.cost_usd > 0 && <p className="mt-0.5 px-1 text-xs text-muted-foreground tabular-nums">{usd(m.cost_usd)}</p>}
      {m.proposal && <div className="w-full max-w-[92%]"><ProposalCard p={m.proposal} next={next} busy={busy} onDecide={(v) => onDecide(m.id, v)} /></div>}
    </li>
  )
}

/** Chat about one idea. It knows the brief, the files and the repo, and can only propose brief edits. Each answer is one
 *  model call that starts with Send and shows its cost under it. */
export function ChatPanel({ idea, onClose }: { idea: Idea; onClose: () => void }) {
  const estimates = useEstimates().data ?? DEFAULT_ESTIMATES
  const chat = useIdeaChat(idea.id)
  const send = useSendChat(idea.id)
  const decide = useDecideProposal(idea.id)
  const [text, setText] = useState('')
  const [asked, setAsked] = useState<string | null>(null) // the message being answered, or the one whose answer failed
  const end = useRef<HTMLDivElement>(null)
  const messages = chat.data?.messages ?? []
  const next = idea.brief_versions + 1

  useEffect(() => { end.current?.scrollIntoView?.({ block: 'end' }) }, [messages.length, send.isPending, send.isError])

  const ask = (t: string) => {
    const v = t.trim()
    if (!v || send.isPending) return
    setAsked(v)
    setText('')
    send.mutate(v, { onSuccess: () => setAsked(null) })
  }
  const footer = (
    <div className="flex flex-col gap-2">
      <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); ask(text) }}>
        <Textarea
          value={text}
          rows={2}
          aria-label="Message"
          placeholder="Ask about this idea… (Ctrl/Cmd+Enter sends)"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); ask(text) } }}
          className="min-h-11 flex-1 resize-none text-base md:text-sm"
        />
        <Button type="submit" className={ACTION_BTN} disabled={!text.trim() || send.isPending} aria-label={`Send · about ${approx(estimates.chat)}`}><SendIcon aria-hidden />Send</Button>
      </form>
      <p className="text-xs text-muted-foreground tabular-nums">Each answer shows its cost ({approx(estimates.chat)}) · {usd(chat.data?.total_cost_usd ?? 0)} in this chat · no spending cap</p>
    </div>
  )

  return (
    <AiSurface kind="sheet" testId="chat-panel" title="Chat" description="Talk the idea through. It can propose edits to the brief; you accept or reject them." onClose={onClose} footer={footer}>
      {chat.isError ? (
        <p role="alert" className="text-sm text-destructive">{chat.error.message}</p>
      ) : messages.length === 0 && !send.isPending && !send.isError ? (
        <div data-testid="chat-empty" className="flex flex-col gap-3">
          <p className="text-sm">It knows this idea&apos;s brief, notes and files, and can look at the repo. Nothing is sent until you press Send.</p>
          <div className="flex flex-wrap gap-2">
            {(chat.data?.examples ?? []).map((ex) => (
              <button key={ex} type="button" className="min-h-11 rounded-full border px-3 py-1 text-left text-sm hover:bg-muted" onClick={() => setText(ex)}>{ex}</button>
            ))}
          </div>
        </div>
      ) : (
        <ul className="flex flex-col gap-3" aria-label="Conversation" aria-live="polite">
          {messages.map((m) => <Bubble key={m.id} m={m} next={next} busy={decide.isPending} onDecide={(messageId, verdict) => decide.mutate({ messageId, verdict })} />)}
          {asked && (send.isPending || send.isError) && (
            <li className="flex flex-col items-end"><div className="max-w-[92%] rounded-2xl bg-primary px-3 py-2 text-sm break-words whitespace-pre-wrap text-primary-foreground">{asked}</div></li>
          )}
          {send.isPending && (
            <li data-testid="chat-answering" role="status" aria-label="Answering" className="flex gap-1 px-2 py-3">
              {[0, 1, 2].map((i) => <span key={i} className="size-2 animate-pulse rounded-full bg-muted-foreground/60" style={{ animationDelay: `${i * 150}ms` }} />)}
            </li>
          )}
          {send.isError && asked && (
            <li role="alert" data-testid="chat-failed" className="flex items-start gap-2 rounded-xl border border-red-300 bg-red-50 p-3 text-sm dark:border-red-800/60 dark:bg-red-950/30">
              <TriangleAlertIcon className="mt-0.5 size-4 shrink-0 text-red-600" aria-hidden />
              <div className="min-w-0 flex-1"><p className="font-medium">No answer</p><p className="break-words">{send.error.message}</p></div>
              <Button type="button" variant="outline" className="h-11 md:h-9" onClick={() => ask(asked)}>Retry</Button>
            </li>
          )}
        </ul>
      )}
      {decide.isError && <p role="alert" className="mt-3 text-sm text-destructive">{decide.error.message}</p>}
      <div ref={end} />
    </AiSurface>
  )
}
