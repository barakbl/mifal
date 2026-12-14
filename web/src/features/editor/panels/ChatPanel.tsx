import { useEffect, useRef, useState } from 'react'
import { useComposerKeys } from '@/lib/composer-keys'
import { CheckIcon, LoaderCircleIcon, RotateCcwIcon, SendIcon, SparklesIcon, XIcon } from 'lucide-react'
import { Drawer, DrawerClose, DrawerContent, DrawerDescription, DrawerHeader, DrawerTitle } from '@/components/ui/drawer'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { useWorkflowChat } from '@/hooks/use-runtime'
import type { WorkflowGraph } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { GrillFlow } from '@/features/grill/GrillFlow'
import { QuestionCards, lastAnswerIndex } from '@/features/skills/QuestionCards'
import { SkillBanner } from '@/features/skills/SkillBanner'
import { TldrChip } from '@/features/skills/TldrChip'
import { SkillBar } from '@/features/skills/SkillBar'
import { GRILL_SKILL_ID, isSkillRefused, loadSkill, refusedNote, skillRef, startMessage, useActiveSkills, type LoadedSkill } from '@/features/skills/hooks'
import { useRepoId } from '@/lib/repo'
import { useEditor, useEditorStoreApi } from '../lib/context'
import { diffGraphs, type GraphDiff } from '../lib/diff'
import { useEditorUi, type ChatItem } from '../lib/ui-store'
import { usePersistence } from '../persistence'

let nextId = 1
const withId = (item: ChatItem): ChatItem => ({ ...item, id: nextId++ })
const MAX_MESSAGES = 30 // the server's limit per request
const STARTERS = ['Review this workflow', 'Any improvements?', 'What happens when a check fails?']

/** "+2 nodes · 1 node changed · +1 connection" for a proposal. */
export function summarizeDiff(d: GraphDiff): string {
  const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? '' : 's'}`
  const parts: string[] = []
  if (d.nodes.added.length) parts.push(`+${plural(d.nodes.added.length, 'node')}`)
  if (d.nodes.removed.length) parts.push(`−${plural(d.nodes.removed.length, 'node')}`)
  if (d.nodes.changed.length) parts.push(`${plural(d.nodes.changed.length, 'node')} changed`)
  if (d.edges.added.length) parts.push(`+${plural(d.edges.added.length, 'connection')}`)
  if (d.edges.removed.length) parts.push(`−${plural(d.edges.removed.length, 'connection')}`)
  if (d.edges.changed.length) parts.push(`${plural(d.edges.changed.length, 'connection')} changed`)
  if (d.nodes.moved.length) parts.push(`${plural(d.nodes.moved.length, 'node')} moved`)
  return parts.length ? parts.join(' · ') : 'No changes'
}

/** The chat with the planner about the workflow being edited. History is kept in the editor UI store (this session). */
export function ChatPanel({ className }: { className?: string }) {
  const p = usePersistence()
  const storeApi = useEditorStoreApi()
  const graph = useEditor((s) => s.graph)
  const items = useEditorUi((s) => s.chat)
  const pending = useEditorUi((s) => s.chatPending)
  const set = useEditorUi((s) => s.set)
  const chat = useWorkflowChat(p.id)
  const repo = useRepoId()
  const skills = useActiveSkills(repo, 'workflow')
  const skill = useEditorUi((s) => s.chatSkill)
  const [text, setText] = useState('')
  // an active "Grill me": the text typed when it started and the graph its questions are about
  const [grill, setGrill] = useState<{ text: string; base: WorkflowGraph } | null>(null)
  const end = useRef<HTMLDivElement>(null)
  const log = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const el = log.current
    const last = items[items.length - 1]
    // do not yank the view when the user scrolled up to read earlier replies
    const near = !el || el.scrollHeight - el.scrollTop - el.clientHeight < 120
    if (near || last?.role === 'user' || pending) end.current?.scrollIntoView?.({ block: 'end' })
  }, [items.length, pending, grill]) // eslint-disable-line react-hooks/exhaustive-deps

  const ask = async (history: ChatItem[], loaded: LoadedSkill | null = skill) => {
    const send = history.filter((i) => !i.error).map(({ role, content }) => ({ role, content }))
    const session = useEditorUi.getState().chatSession
    const sent = storeApi.getState().graph
    set({ chat: history, chatPending: true })
    const append = (item: ChatItem) => {
      const st = useEditorUi.getState()
      if (st.chatSession !== session) return // the chat was cleared or the editor reset while waiting
      set({ chat: [...st.chat, item], chatPending: false })
    }
    try {
      const ref = skillRef(loaded)
      const res = await chat.mutateAsync({ graph: sent, messages: send, ...(ref ? { skill: ref } : {}) })
      if (loaded && useEditorUi.getState().chatSession === session) {
        const cur = useEditorUi.getState().chatSkill
        if (cur?.id === loaded.id) set({ chatSkill: { ...cur, resume: true } })
      }
      append(withId({ role: 'assistant', content: res.reply, proposal: res.proposal, baseGraph: sent, questions: res.questions }))
    } catch (e) {
      if (loaded && isSkillRefused(e)) {
        if (useEditorUi.getState().chatSession === session && useEditorUi.getState().chatSkill?.id === loaded.id) set({ chatSkill: null })
        append(withId({ role: 'assistant', content: refusedNote(loaded.label), error: true }))
        return
      }
      const msg = e instanceof Error ? e.message : 'Unknown error'
      append(withId({ role: 'assistant', content: `Could not get an answer: ${msg}`, error: true }))
    }
  }
  const clear = () => {
    setGrill(null)
    set({ chat: [], chatPending: false, chatSkill: null, chatSession: useEditorUi.getState().chatSession + 1 })
  }
  const startGrill = (notes?: string) => {
    if (pending || grill) return
    setGrill({ text: [text.trim(), notes?.trim()].filter(Boolean).join('\n\n'), base: storeApi.getState().graph })
    setText('')
  }
  const applyGrill = (proposal: WorkflowGraph) => {
    storeApi.getState().applyGraph(proposal)
    set({ chat: [...useEditorUi.getState().chat, withId({ role: 'assistant', content: 'Applied the grill-me suggestions to the workflow. Undo reverts it.' })] })
  }
  const startSkill = (s: { id: string; label: string; icon: string }, args: string) => {
    if (pending || full) return
    if (s.id === GRILL_SKILL_ID) { startGrill(args); return } // keeps its structured flow
    const loaded = loadSkill(s, args)
    set({ chatSkill: loaded })
    void ask([...items.filter((i) => !i.error), withId({ role: 'user', content: startMessage(s.label, args) })], loaded)
  }
  const full = items.filter((i) => !i.error).length >= MAX_MESSAGES

  const sendText = (t: string): boolean => {
    const content = t.trim()
    if (!content || pending || full) return false
    void ask([...items.filter((i) => !i.error), withId({ role: 'user', content })])
    return true
  }
  const submit = () => {
    if (sendText(text)) setText('') // keep the draft while a reply is pending
  }
  const { onKeyDown: composerKeys } = useComposerKeys(() => submit())
  const retry = () => void ask(items.filter((i) => !i.error))
  const apply = (index: number) => {
    const item = useEditorUi.getState().chat[index]
    if (!item?.proposal || item.applied) return
    storeApi.getState().applyGraph(item.proposal)
    set({ chat: useEditorUi.getState().chat.map((it, i) => (i === index ? { ...it, applied: true } : it)) })
  }

  return (
    <section className={cn('flex min-h-0 flex-col bg-background', className)} data-testid="workflow-chat" aria-label="Workflow chat">
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-4" role="log" aria-label="Messages" data-testid="chat-messages" ref={log}>
        {items.length > 0 && (
          <div className="flex items-center justify-end gap-1">
            <Button type="button" variant="ghost" size="sm" onClick={clear} data-testid="chat-clear" className="text-muted-foreground">
              New chat
            </Button>
          </div>
        )}
        {items.length === 0 && !grill && (
          <div className="flex flex-col items-start gap-3 text-sm text-muted-foreground">
            <p>
              Ask about this workflow. The planner sees the graph you are editing, gives tips and can suggest edits.
              Nothing changes until you apply it. The conversation is not saved.
            </p>
            <div className="flex flex-wrap gap-2">
              {STARTERS.map((s) => (
                <Button key={s} type="button" variant="outline" size="sm" disabled={pending} onClick={() => sendText(s)} className="h-auto min-h-9 py-1.5 text-left whitespace-normal">
                  <SparklesIcon /> {s}
                </Button>
              ))}
            </div>
          </div>
        )}
        {items.map((it, i) => (
          <div key={it.id ?? i} className={cn('flex flex-col gap-2', it.role === 'user' ? 'items-end' : 'items-start')}>
            <p
              data-testid={`chat-${it.role}`}
              className={cn(
                'max-w-[92%] rounded-xl px-3 py-2 text-sm break-words whitespace-pre-wrap',
                it.role === 'user' ? 'bg-primary text-primary-foreground' : 'bg-card ring-1 ring-border',
                it.error && 'text-status-fail-text',
              )}
            >
              {it.content}
            </p>
            {it.questions && it.questions.length > 0 && i === lastAnswerIndex(items) && (
              <QuestionCards questions={it.questions} disabled={pending} onSend={(t) => sendText(t)} />
            )}
            {it.error && (
              <Button type="button" variant="outline" size="sm" onClick={retry} disabled={pending} data-testid="chat-retry">
                <RotateCcwIcon /> Retry
              </Button>
            )}
            {it.proposal && <ProposalCard base={graph} stale={Boolean(it.baseGraph) && it.baseGraph !== graph} proposal={it.proposal} applied={Boolean(it.applied)} onApply={() => apply(i)} label={`Apply suggested edit from message ${i + 1}`} />}
          </div>
        ))}
        {grill && (
          <GrillFlow
            text={grill.text}
            getContext={() => ({ kind: 'workflow', graph: storeApi.getState().graph })}
            stale={grill.base !== graph}
            applyLabel="Approve and apply to workflow"
            canApply={(res) => res.proposal_graph !== null}
            preview={(res) => <p className="break-words text-muted-foreground" data-testid="grill-diff">{res.proposal_graph ? summarizeDiff(diffGraphs(graph, res.proposal_graph)) : ''}</p>}
            onApply={(res) => res.proposal_graph && applyGrill(res.proposal_graph)}
            onClose={() => setGrill(null)}
          />
        )}
        {pending && (
          <p className="inline-flex items-center gap-2 text-sm text-muted-foreground" data-testid="chat-pending">
            <LoaderCircleIcon className="size-4 animate-spin motion-reduce:animate-none" aria-hidden /> The planner is reading…
          </p>
        )}
        <div ref={end} />
      </div>
      <TldrChip repo={repo} chat="workflow" className="px-3 pt-1" />
      {((skills.data?.length ?? 0) > 0 || skills.isError || skill) && (
        <div className="space-y-2 border-t px-3 pt-2">
          {skill && <SkillBanner label={skill.label} icon={skill.icon} onEnd={() => set({ chatSkill: null })} disabled={pending} />}
          <SkillBar skills={skills.data ?? []} onStart={startSkill} disabled={pending || full || grill !== null} error={skills.isError} onRetry={() => void skills.refetch()} />
        </div>
      )}
      <form
        className="flex items-end gap-2 border-t p-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]"
        onSubmit={(e) => {
          e.preventDefault()
          submit()
        }}
      >
        <Textarea
          data-testid="chat-input"
          aria-label="Message the planner"
          value={text}
          rows={1}
          placeholder={full ? 'This chat is full. Start a new chat.' : 'Ask about this workflow…'}
          disabled={full}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={composerKeys}
          className="max-h-32 min-h-10 resize-none"
        />
        <Button type="submit" size="icon" aria-label="Send" data-testid="chat-send" disabled={!text.trim() || pending || full} className="size-11 md:size-8">
          <SendIcon />
        </Button>
      </form>
    </section>
  )
}

function ProposalCard({ base, stale, proposal, applied, onApply, label }: { label: string; base: WorkflowGraph; stale: boolean; proposal: WorkflowGraph; applied: boolean; onApply: () => void }) {
  const summary = applied ? 'Applied to the editor. Undo reverts it.' : summarizeDiff(diffGraphs(base, proposal))
  return (
    <div role="group" aria-label="Suggested edit" className="w-full rounded-xl border bg-card p-3 text-sm shadow-xs" data-testid="chat-proposal">
      <p className="mb-1 text-xs font-medium tracking-wide text-muted-foreground uppercase">Suggested edit</p>
      <p role="status" className="break-words text-muted-foreground" data-testid="chat-proposal-summary">{summary}</p>
      {stale && !applied && (
        <p className="mt-1 text-xs text-status-fail-text" data-testid="chat-proposal-stale">
          The workflow changed since this suggestion. Applying replaces your newer edits (Undo reverts it).
        </p>
      )}
      <Button
        type="button"
        size="sm"
        variant={applied ? 'secondary' : 'default'}
        disabled={applied}
        onClick={onApply}
        data-testid="chat-apply"
        aria-label={applied ? undefined : label}
        className="mt-3"
      >
        {applied ? <CheckIcon /> : <SparklesIcon />}
        {applied ? 'Applied' : stale ? 'Apply anyway' : 'Apply to workflow'}
      </Button>
    </div>
  )
}

/** Desktop: a side panel next to the canvas. */
export function ChatAside() {
  const set = useEditorUi((s) => s.set)
  return (
    <aside data-testid="chat-panel" aria-label="Workflow chat" onKeyDown={(e) => { if (e.key === 'Escape') set({ chatOpen: false }) }} className="flex w-80 shrink-0 flex-col border-l bg-background xl:w-96">
      <div className="flex h-11 shrink-0 items-center justify-between border-b pr-1.5 pl-4">
        <h2 className="text-sm font-medium">Chat</h2>
        <Button variant="ghost" size="icon" aria-label="Close chat" data-testid="chat-close" onClick={() => set({ chatOpen: false })}>
          <XIcon />
        </Button>
      </div>
      <ChatPanel className="flex-1" />
    </aside>
  )
}

/** Mobile: a bottom sheet (dvh-sized so the on-screen keyboard and browser bars do not cover the input). */
export function ChatDrawer() {
  const open = useEditorUi((s) => s.chatOpen)
  const set = useEditorUi((s) => s.set)
  return (
    <Drawer open={open} onOpenChange={(o) => set({ chatOpen: o })} showSwipeHandle>
      <DrawerContent data-testid="chat-panel" className="h-[85dvh] max-h-[85dvh]">
        <DrawerHeader className="flex-row items-center pb-1 text-left">
          <div className="min-w-0 flex-1">
            <DrawerTitle>Chat</DrawerTitle>
            <DrawerDescription className="sr-only">Ask the planner about this workflow</DrawerDescription>
          </div>
          <DrawerClose render={<Button variant="ghost" size="icon" aria-label="Close chat" data-testid="chat-close" className="size-11" />}>
            <XIcon />
          </DrawerClose>
        </DrawerHeader>
        <ChatPanel className="min-h-0 flex-1" />
      </DrawerContent>
    </Drawer>
  )
}
