import { useEffect, useMemo, useRef, useState } from 'react'
import { useComposerKeys } from '@/lib/composer-keys'
import { LoaderCircleIcon, MessageSquareIcon, PanelRightCloseIcon, RotateCcwIcon, SendIcon, SparklesIcon, XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Drawer, DrawerClose, DrawerContent, DrawerDescription, DrawerHeader, DrawerTitle } from '@/components/ui/drawer'
import { Textarea } from '@/components/ui/textarea'
import { QuestionCards, lastAnswerIndex } from '@/features/skills/QuestionCards'
import { SkillBanner } from '@/features/skills/SkillBanner'
import { TldrChip } from '@/features/skills/TldrChip'
import { SkillBar } from '@/features/skills/SkillBar'
import { isSkillRefused, loadSkill, refusedNote, skillRef, startMessage, useActiveSkills, type LoadedSkill } from '@/features/skills/hooks'
import type { ChatQuestion, FollowUpFixed, FollowUpPick } from '@/lib/api/types'
import { useMediaQuery } from '@/lib/media'
import { useRepoId } from '@/lib/repo'
import { SaveAsIdeaButton } from '@/features/ideas/SaveAsIdeaButton'
import { PublishPageButton } from '@/features/publish/PublishPageButton'
import { cn } from '@/lib/utils'
import { BoardPicker, useBoard } from './Dialogs'
import { useFollowUps, useFollowUpsChat } from './hooks'
import { FixedList, PickCard, type PickState } from './PickCard'

/** True below the lg breakpoint (1024px): the chat is a sheet there, so the list keeps its width. */
const useIsNarrow = () => useMediaQuery('(max-width: 1023px)')
const COLLAPSED_KEY = 'mifal.followups-chat.collapsed'

const MAX_MESSAGES = 30 // the server's limit per request
const STARTERS = ['What are the security ones about?', 'Which follow-ups come up most often?']

interface Item {
  id: number
  role: 'user' | 'assistant'
  content: string
  error?: boolean
  picks?: FollowUpPick[]
  fixed?: FollowUpFixed[]
  questions?: ChatQuestion[]
  /** Per pick (by index): the created issue and whether its follow-ups are linked; kept here so a remount restores it. */
  pickStates?: Record<number, PickState>
}

let nextId = 1

/** The conversation, kept above the panel so closing the mobile sheet does not lose it (it is not saved anywhere). */
export function useFollowUpsChatState() {
  const [items, setItems] = useState<Item[]>([])
  const [pending, setPending] = useState(false)
  const [skill, setSkill] = useState<LoadedSkill | null>(null)
  const [session, setSession] = useState(0)
  return { items, setItems, pending, setPending, skill, setSkill, session, setSession }
}
export type ChatState = ReturnType<typeof useFollowUpsChatState>

/** The board the picks come from most often (their source follow-ups' workflow), when it is one of the active boards. */
export function commonBoard(picks: FollowUpPick[], workflowOf: Map<number, string | null>): string | null {
  const counts = new Map<string, number>()
  for (const p of picks) for (const id of p.source_ids) {
    const w = workflowOf.get(id)
    if (w) counts.set(w, (counts.get(w) ?? 0) + 1)
  }
  let best: string | null = null
  let n = 0
  for (const [w, c] of counts) if (c > n) { best = w; n = c }
  return best
}

export function FollowUpsChat({ state, className }: { state: ChatState; className?: string }) {
  const { items, setItems, pending, setPending, skill, setSkill, session, setSession } = state
  const repo = useRepoId()
  const chat = useFollowUpsChat()
  const skills = useActiveSkills(repo, 'followups')
  const list = useFollowUps()
  const [text, setText] = useState('')
  const end = useRef<HTMLDivElement>(null)
  const sessionRef = useRef(session)
  sessionRef.current = session
  useEffect(() => {
    end.current?.scrollIntoView?.({ block: 'end' })
  }, [items.length, pending])

  const pendingIds = useMemo(() => (list.data ? new Set(list.data.map((f) => f.id)) : null), [list.data])
  const workflowOf = useMemo(() => new Map((list.data ?? []).map((f) => [f.id, f.workflow_id] as const)), [list.data])
  const lastPicks = [...items].reverse().find((i) => i.picks && i.picks.length > 0)?.picks ?? []
  const board = useBoard(commonBoard(lastPicks, workflowOf))
  const full = items.filter((i) => !i.error).length >= MAX_MESSAGES

  const ask = async (history: Item[], loaded: LoadedSkill | null = skill) => {
    const mine = sessionRef.current
    const send = history.filter((i) => !i.error).map(({ role, content }) => ({ role, content }))
    setItems(history)
    setPending(true)
    const append = (item: Item) => {
      if (sessionRef.current !== mine) return // a new chat was started while waiting
      setItems((cur) => [...cur, item])
      setPending(false)
    }
    try {
      const ref = skillRef(loaded)
      const res = await chat.mutateAsync({ messages: send, ...(ref ? { skill: ref } : {}) })
      if (loaded && sessionRef.current === mine) setSkill((cur) => (cur?.id === loaded.id ? { ...cur, resume: true } : cur))
      append({ id: nextId++, role: 'assistant', content: res.reply, picks: res.picks, fixed: res.already_fixed, questions: res.questions })
    } catch (e) {
      if (loaded && isSkillRefused(e)) {
        if (sessionRef.current === mine) setSkill((cur) => (cur?.id === loaded.id ? null : cur))
        append({ id: nextId++, role: 'assistant', content: refusedNote(loaded.label), error: true })
        return
      }
      append({ id: nextId++, role: 'assistant', content: `Could not get an answer: ${e instanceof Error ? e.message : 'Unknown error'}`, error: true })
    }
  }
  const onPickState = (itemId: number, n: number, patch: PickState) =>
    setItems((cur) => cur.map((x) => (x.id === itemId ? { ...x, pickStates: { ...x.pickStates, [n]: { ...x.pickStates?.[n], ...patch } } } : x)))
  const sendText = (t: string): boolean => {
    const content = t.trim()
    if (!content || pending || full) return false
    void ask([...items.filter((i) => !i.error), { id: nextId++, role: 'user', content }])
    return true
  }
  const submit = () => {
    if (sendText(text)) setText('')
  }
  const { onKeyDown: composerKeys } = useComposerKeys(() => submit())
  const startSkill = (s: { id: string; label: string; icon: string }, args: string) => {
    if (pending || full) return
    const loaded = loadSkill(s, args)
    setSkill(loaded)
    void ask([...items.filter((i) => !i.error), { id: nextId++, role: 'user', content: startMessage(s.label, args) }], loaded)
  }
  const clear = () => {
    setSession((n) => n + 1)
    setItems([])
    setPending(false)
    setSkill(null)
  }
  const retry = () => void ask(items.filter((i) => !i.error))
  const lastIdx = lastAnswerIndex(items)

  return (
    <section className={cn('flex min-h-0 flex-col bg-background', className)} data-testid="followups-chat" aria-label="Follow-ups chat">
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-4" role="log" aria-label="Messages" data-testid="chat-messages">
        {items.length > 0 && (
          <div className="flex justify-end">
            <Button type="button" variant="ghost" size="sm" onClick={clear} data-testid="chat-clear" className="text-muted-foreground">New chat</Button>
          </div>
        )}
        {items.length === 0 && (
          <div className="flex flex-col items-start gap-3 text-sm text-muted-foreground">
            <p>
              Ask about the open follow-ups, or run <strong>Top 5 worth doing</strong>: it checks them against the current code and
              drafts a ticket for each pick. It only reads; nothing changes until you press a button. The conversation is not saved.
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
          <div key={it.id} className={cn('flex flex-col gap-2', it.role === 'user' ? 'items-end' : 'items-start')}>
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
            {it.role === 'assistant' && !it.error && (
              <div className="flex flex-wrap items-center gap-1">
                <PublishPageButton repo={repo} markdown={it.content} />
                <SaveAsIdeaButton text={it.content} detail="follow-ups chat" />
              </div>
            )}
            {it.picks?.map((p, n) => <PickCard key={`${p.source_ids.join('-')}-${n}`} pick={p} index={n} board={board.value} pendingIds={pendingIds} state={it.pickStates?.[n]} onState={(patch) => onPickState(it.id, n, patch)} />)}
            {it.fixed && it.fixed.length > 0 && <FixedList fixed={it.fixed} pendingIds={pendingIds} />}
            {it.questions && it.questions.length > 0 && i === lastIdx && (
              <QuestionCards questions={it.questions} disabled={pending} onSend={(t) => sendText(t)} />
            )}
            {it.error && (
              <Button type="button" variant="outline" size="sm" onClick={retry} disabled={pending} data-testid="chat-retry">
                <RotateCcwIcon /> Retry
              </Button>
            )}
          </div>
        ))}
        {pending && (
          <p className="inline-flex items-center gap-2 text-sm text-muted-foreground" data-testid="chat-pending">
            <LoaderCircleIcon className="size-4 animate-spin motion-reduce:animate-none" aria-hidden /> Reading the follow-ups and the code…
          </p>
        )}
        <div ref={end} />
      </div>
      {lastPicks.length > 0 && (
        <div className="space-y-1 border-t px-3 pt-2" data-testid="pick-board">
          <label htmlFor="followups-chat-board" className="text-xs font-medium text-muted-foreground">Create tickets on board</label>
          <BoardPicker id="followups-chat-board" value={board.value} onChange={board.setPicked} />
        </div>
      )}
      <TldrChip repo={repo} chat="followups" className="px-3 pt-1" />
      {((skills.data?.length ?? 0) > 0 || skills.isError || skill) && (
        <div className="space-y-2 border-t px-3 pt-2">
          {skill && <SkillBanner label={skill.label} icon={skill.icon} onEnd={() => setSkill(null)} disabled={pending} />}
          <SkillBar skills={skills.data ?? []} onStart={startSkill} disabled={pending || full} error={skills.isError} onRetry={() => void skills.refetch()} />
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
          aria-label="Message about the follow-ups"
          value={text}
          rows={1}
          placeholder={full ? 'This chat is full. Start a new chat.' : 'Ask about the follow-ups…'}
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

function readCollapsed(): boolean {
  try { return window.localStorage.getItem(COLLAPSED_KEY) === '1' } catch { return false }
}

/**
 * The Follow-ups page with the chat: a docked panel on the right at lg+ (it can be collapsed), a bottom sheet (opened by a
 * button) below. `children` always sits at the same place in the tree, so crossing 1024px does not remount the page and
 * its selection and expanded groups survive.
 */
export function WithFollowUpsChat({ children }: { children: React.ReactNode }) {
  const mobile = useIsNarrow()
  const state = useFollowUpsChatState()
  const [open, setOpen] = useState(false)
  const [collapsed, setCollapsed] = useState(readCollapsed)
  const setCollapsedSaved = (v: boolean) => {
    setCollapsed(v)
    try { window.localStorage.setItem(COLLAPSED_KEY, v ? '1' : '0') } catch { /* private mode: the choice lasts until reload */ }
  }
  const showPanel = !mobile && !collapsed
  return (
    <div className="flex min-h-dvh items-start">
      <div className="min-w-0 flex-1">{children}</div>
      {showPanel && (
        <aside data-testid="followups-chat-panel" aria-label="Follow-ups chat" className="sticky top-0 flex h-dvh w-80 shrink-0 flex-col border-l bg-background xl:w-96">
          <div className="flex h-11 shrink-0 items-center gap-2 border-b pr-1.5 pl-4">
            <h2 className="min-w-0 flex-1 text-sm font-medium">Ask about follow-ups</h2>
            <Button type="button" variant="ghost" size="icon" aria-label="Collapse chat" data-testid="followups-chat-collapse" className="size-8" onClick={() => setCollapsedSaved(true)}>
              <PanelRightCloseIcon />
            </Button>
          </div>
          <FollowUpsChat state={state} className="min-h-0 flex-1" />
        </aside>
      )}
      {!mobile && collapsed && (
        <Button
          type="button"
          data-testid="followups-chat-reopen"
          onClick={() => setCollapsedSaved(false)}
          className="fixed right-4 bottom-4 z-30 h-10 rounded-full px-4 shadow-lg [body:has([data-testid=bulk-bar])_&]:hidden"
        >
          <MessageSquareIcon /> Ask
        </Button>
      )}
      {mobile && (
        <>
          <Button
            type="button"
            data-testid="followups-chat-open"
            onClick={() => setOpen(true)}
            className="fixed right-4 bottom-[calc(4.5rem+env(safe-area-inset-bottom))] z-30 h-12 rounded-full px-4 shadow-lg [body:has([data-testid=bulk-bar])_&]:hidden"
          >
            <MessageSquareIcon /> Ask
          </Button>
          <Drawer open={open} onOpenChange={setOpen} showSwipeHandle>
            <DrawerContent data-testid="followups-chat-panel" className="h-[min(85dvh,calc(var(--vvh,100dvh)*0.85))] max-h-[calc(var(--vvh,100dvh)*0.85)] data-[swipe-direction=down]:bottom-[var(--kb-inset,0px)]!">
              <DrawerHeader className="flex-row items-center pb-1 text-left">
                <div className="min-w-0 flex-1">
                  <DrawerTitle>Ask about follow-ups</DrawerTitle>
                  <DrawerDescription className="sr-only">Chat about the open follow-ups</DrawerDescription>
                </div>
                <DrawerClose render={<Button variant="ghost" size="icon" aria-label="Close chat" data-testid="followups-chat-close" className="size-11" />}>
                  <XIcon />
                </DrawerClose>
              </DrawerHeader>
              <FollowUpsChat state={state} className="min-h-0 flex-1" />
            </DrawerContent>
          </Drawer>
        </>
      )}
    </div>
  )
}
