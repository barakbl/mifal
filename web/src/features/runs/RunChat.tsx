import { replaceFacts } from '@/features/board/replaces'
import { useComposerKeys } from '@/lib/composer-keys'
import { ReplaceDialog } from '@/features/board/ReplaceDialog'
import { useEffect, useRef, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { BotIcon, CheckIcon, ExternalLinkIcon, LoaderCircleIcon, MessageSquareIcon, RotateCcwIcon, SendIcon, TicketIcon, XIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { api, qk } from '@/lib/api/client'
import type { ChatQuestion, ReplaceFacts, RunChatAction, RunChatMessage } from '@/lib/api/types'
import { QuestionCards, lastAnswerIndex } from '@/features/skills/QuestionCards'
import { SkillBanner } from '@/features/skills/SkillBanner'
import { TldrChip } from '@/features/skills/TldrChip'
import { SkillBar } from '@/features/skills/SkillBar'
import { isSkillRefused, loadSkill, refusedNote, skillRef, startMessage, useActiveSkills, type LoadedSkill } from '@/features/skills/hooks'
import { useRepoId } from '@/lib/repo'
import { SaveAsIdeaButton } from '@/features/ideas/SaveAsIdeaButton'
import { PublishPageButton } from '@/features/publish/PublishPageButton'
import { cn } from '@/lib/utils'
import { useRunChat } from './hooks'

type ActionStatus = 'idle' | 'busy' | 'done' | 'dismissed'
interface ActionState { action: RunChatAction; status: ActionStatus; error?: string; link?: { label: string; href: string } }
interface Item { role: 'user' | 'assistant'; content: string; actions?: ActionState[]; error?: boolean; questions?: ChatQuestion[] }

const SUGGESTIONS = ['What failed and what needs fixing?', 'Retry this run', 'Open a research ticket about this failure']
const RESEARCH_SUGGESTIONS = ['Summarise the key findings', 'Create tickets from this research', 'What are the biggest open questions?']

export interface RunChatProps {
  ticket: string
  seq: number
  /** switch to the run a confirmed retry queued */
  onSelectSeq: (seq: number) => void
  /** a finished deep-research run: chat about the document and create tickets from it */
  research?: boolean
}

/** Chat with the run's orchestrator. It only proposes actions; nothing runs until the person confirms the card. */
export function RunChat({ ticket, seq, onSelectSeq, research }: RunChatProps) {
  const [open, setOpen] = useState(false)
  return (
    <section data-testid="run-chat" aria-label="Run chat">
      {!open ? (
        <Button variant="outline" size="sm" onClick={() => setOpen(true)} data-testid="run-chat-open">
          <MessageSquareIcon /> {research ? 'Chat about this research' : 'Ask about this run'}
        </Button>
      ) : (
        <ChatPanel ticket={ticket} seq={seq} onSelectSeq={onSelectSeq} research={research} onClose={() => setOpen(false)} />
      )}
    </section>
  )
}

function ChatPanel({ ticket, seq, onSelectSeq, research, onClose }: RunChatProps & { onClose: () => void }) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const chat = useRunChat(ticket, seq)
  const [items, setItems] = useState<Item[]>([])
  const [draft, setDraft] = useState('')
  const skills = useActiveSkills(repo, 'run')
  const [skill, setSkill] = useState<LoadedSkill | null>(null)
  const endRef = useRef<HTMLDivElement>(null)
  const issueNo = Number(ticket)

  useEffect(() => { endRef.current?.scrollIntoView?.({ block: 'end' }) }, [items, chat.isPending])

  const send = (text: string, loaded: LoadedSkill | null = skill) => {
    const message = text.trim()
    if (!message || chat.isPending) return
    const history: RunChatMessage[] = [...items.filter((i) => !i.error), { role: 'user' as const, content: message }]
      .map(({ role, content }) => ({ role, content }))
    setItems((cur) => [...cur, { role: 'user', content: message }])
    setDraft('')
    chat.mutate({ messages: history, skill: skillRef(loaded) }, {
      onSuccess: (res) => {
        if (loaded) setSkill((cur) => (cur?.id === loaded.id ? { ...cur, resume: true } : cur))
        setItems((cur) => [...cur, {
          role: 'assistant', content: res.reply, actions: res.actions.map((action) => ({ action, status: 'idle' as const })),
          questions: res.questions,
        }])
      },
      onError: (e) => {
        const refused = loaded != null && isSkillRefused(e)
        if (refused) setSkill((cur) => (cur?.id === loaded.id ? null : cur))
        setItems((cur) => [...cur, { role: 'assistant', content: refused ? refusedNote(loaded.label) : e instanceof Error ? e.message : 'The chat failed.', error: true }])
      },
    })
  }
  const { onKeyDown: composerKeys } = useComposerKeys(() => send(draft))

  const startSkill = (s: { id: string; label: string; icon: string }, args: string) => {
    const loaded = loadSkill(s, args)
    setSkill(loaded)
    send(startMessage(s.label, args), loaded)
  }

  const patch = (idx: number, ai: number, next: Partial<ActionState>) =>
    setItems((cur) => cur.map((it, i) => (i !== idx ? it : { ...it, actions: it.actions?.map((a, j) => (j === ai ? { ...a, ...next } : a)) })))

  const confirm = useMutation({
    mutationFn: async ({ action, confirmReplace }: { action: RunChatAction; confirmReplace: boolean }) => {
      if (action.type === 'retry') {
        const run = await api.retryIssue(repo, issueNo, {
          mode: action.mode, ...(action.from_seq ? { from_seq: action.from_seq } : {}), ...(confirmReplace ? { confirm_replace: true } : {}),
        })
        return { link: { label: `Run ${run.seq} queued`, href: '' }, seq: run.seq }
      }
      const created = await api.createIssue(repo, { title: action.title, body: action.body, start: false })
      return { link: { label: `Opened #${created.number}`, href: created.url }, seq: null }
    },
  })
  const [replace, setReplace] = useState<{ facts: ReplaceFacts; idx: number; ai: number; action: RunChatAction } | null>(null)
  const run = (idx: number, ai: number, action: RunChatAction, confirmReplace = false) => {
    patch(idx, ai, { status: 'busy', error: undefined })
    confirm.mutate({ action, confirmReplace }, {
      onSuccess: (res) => {
        patch(idx, ai, { status: 'done', link: res.link })
        void qc.invalidateQueries({ queryKey: qk.runs(repo, ticket) })
        void qc.invalidateQueries({ queryKey: qk.run(repo, ticket, seq) })
        void qc.invalidateQueries({ queryKey: ['repo', repo, 'workflow'] })
        if (res.seq != null) { toast.success(`Run ${res.seq} queued`); onSelectSeq(res.seq) } else toast.success(res.link.label)
      },
      onError: (e) => {
        const facts = replaceFacts(e)
        // a reset of a branch with an open PR: the dialog asks (continue on it, start over, or cancel)
        if (facts !== null) { patch(idx, ai, { status: 'idle' }); setReplace({ facts, idx, ai, action }) }
        else patch(idx, ai, { status: 'idle', error: e instanceof Error ? e.message : 'Could not do that' })
      },
    })
  }

  return (
    <div className="flex flex-col overflow-hidden rounded-xl border bg-card" data-testid="run-chat-panel">
      <header className="flex items-center gap-2 border-b px-3 py-2">
        <BotIcon className="size-4 text-muted-foreground" aria-hidden />
        <h2 className="text-sm font-medium">{research ? 'Chat about this research' : 'Ask about this run'}</h2>
        <Button variant="ghost" size="icon-sm" className="ml-auto" onClick={onClose} aria-label="Close chat"><XIcon /></Button>
      </header>
      <div role="log" aria-live="polite" aria-label="Conversation" className="flex max-h-[min(28rem,60dvh)] min-h-24 flex-col gap-3 overflow-y-auto p-3">
        {items.length === 0 && (
          <div className="space-y-2">
            <p className="text-sm text-muted-foreground">{research ? 'Ask about the findings, or have tickets drafted from them. Tickets go to the Backlog and only after you confirm.' : 'Ask what failed, retry the run, or open a research ticket. Anything that changes something asks you first.'}</p>
            <div className="flex flex-wrap gap-1.5">
              {(research ? RESEARCH_SUGGESTIONS : SUGGESTIONS).map((s) => (
                <Button key={s} variant="outline" size="xs" onClick={() => send(s)} disabled={chat.isPending}>{s}</Button>
              ))}
            </div>
          </div>
        )}
        {items.map((it, idx) => (
          <div key={idx} className={cn('flex flex-col gap-2', it.role === 'user' ? 'items-end' : 'items-start')}>
            <div
              className={cn(
                'max-w-[92%] whitespace-pre-wrap break-words rounded-xl px-3 py-2 text-sm',
                it.role === 'user' ? 'bg-primary text-primary-foreground' : it.error ? 'border border-destructive/40 bg-destructive/10 text-destructive' : 'bg-muted',
              )}
              role={it.error ? 'alert' : undefined}
            >
              {it.content}
            </div>
            {it.role === 'assistant' && !it.error && (
              <div className="flex flex-wrap items-center gap-1">
                <PublishPageButton repo={repo} markdown={it.content} />
                <SaveAsIdeaButton text={it.content} detail={`run #${ticket} · chat`} />
              </div>
            )}
            {it.questions && it.questions.length > 0 && idx === lastAnswerIndex(items) && (
              <QuestionCards questions={it.questions} disabled={chat.isPending} onSend={(t) => send(t)} />
            )}
            {it.actions?.map((a, ai) => <ActionCard key={ai} state={a} research={research} onConfirm={() => run(idx, ai, a.action)} onDismiss={() => patch(idx, ai, { status: 'dismissed' })} />)}
          </div>
        ))}
        {chat.isPending && (
          <p className="flex items-center gap-2 text-sm text-muted-foreground" role="status">
            <LoaderCircleIcon className="size-4 animate-spin" aria-hidden /> Thinking…
          </p>
        )}
        <div ref={endRef} />
      </div>
      <TldrChip repo={repo} chat="run" className="px-3 pt-1" />
      {((skills.data?.length ?? 0) > 0 || skills.isError || skill) && (
        <div className="space-y-2 border-t p-2">
          {skill && <SkillBanner label={skill.label} icon={skill.icon} onEnd={() => setSkill(null)} disabled={chat.isPending} />}
          <SkillBar skills={skills.data ?? []} onStart={startSkill} disabled={chat.isPending} error={skills.isError} onRetry={() => void skills.refetch()} />
        </div>
      )}
      <form
        className="flex items-end gap-2 border-t p-2"
        onSubmit={(e) => { e.preventDefault(); send(draft) }}
      >
        <Textarea
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={composerKeys}
          placeholder={research ? 'Ask about the findings or request tickets…' : 'Ask about this run…'}
          aria-label="Message"
          rows={1}
          className="max-h-32 min-h-9 flex-1 resize-none"
        />
        <Button type="submit" size="icon" disabled={!draft.trim() || chat.isPending} aria-label="Send"><SendIcon /></Button>
      </form>
      <ReplaceDialog
        facts={replace?.facts ?? null}
        issue={issueNo}
        onCancel={() => setReplace(null)}
        onContinue={() => {
          const r = replace
          setReplace(null)
          if (r) run(r.idx, r.ai, r.action.type === 'retry' ? { ...r.action, mode: 'resume' } : r.action)
        }}
        onStartOver={() => {
          const r = replace
          setReplace(null)
          if (r) run(r.idx, r.ai, r.action, true)
        }}
      />
    </div>
  )
}

function ActionCard({ state, research, onConfirm, onDismiss }: { state: ActionState; research?: boolean; onConfirm: () => void; onDismiss: () => void }) {
  const { action, status } = state
  if (status === 'dismissed') return null
  const retry = action.type === 'retry'
  return (
    <div className="w-full max-w-[92%] rounded-lg border border-dashed bg-background p-3 text-sm" data-testid={`run-chat-action-${action.type}`}>
      <p className="flex items-center gap-1.5 font-medium">
        {retry ? <RotateCcwIcon className="size-3.5" aria-hidden /> : <TicketIcon className="size-3.5" aria-hidden />}
        {retry ? (action.mode === 'resume' ? 'Retry from where it stopped' : 'Retry from scratch') : research ? 'Create a ticket' : 'Open a research ticket'}
      </p>
      {action.type === 'open_ticket' && (
        <div className="mt-1 space-y-1 text-muted-foreground">
          <p className="font-medium text-foreground">{action.title}</p>
          {action.body && <p className="line-clamp-4 whitespace-pre-wrap">{action.body}</p>}
          <p className="text-xs">It goes to the Backlog; nothing starts until you queue it.</p>
        </div>
      )}
      {state.error && <p className="mt-1 text-xs text-destructive" role="alert">{state.error}</p>}
      <div className="mt-2 flex flex-wrap items-center gap-2">
        {status === 'done' ? (
          <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <CheckIcon className="size-3.5 text-status-ok-text" aria-hidden /> {state.link?.label}
            {state.link?.href && <a href={state.link.href} target="_blank" rel="noreferrer" className="inline-flex items-center gap-0.5 underline">Open <ExternalLinkIcon className="size-3" aria-hidden /></a>}
          </p>
        ) : (
          <>
            <Button size="xs" onClick={onConfirm} disabled={status === 'busy'}>
              {status === 'busy' ? <LoaderCircleIcon className="animate-spin" /> : <CheckIcon />} {retry ? 'Retry' : 'Open ticket'}
            </Button>
            <Button size="xs" variant="ghost" onClick={onDismiss} disabled={status === 'busy'}>Dismiss</Button>
          </>
        )}
      </div>
    </div>
  )
}
