import { useEffect, useRef, useState } from 'react'
import { useComposerKeys } from '@/lib/composer-keys'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { BotIcon, CheckIcon, LoaderCircleIcon, SendIcon, XIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { PublishPageButton } from '@/features/publish/PublishPageButton'
import { useAutoFocus } from '@/hooks/use-mobile'
import { api, qk } from '@/lib/api/client'
import type { ManagerChatAction, RunChatMessage } from '@/lib/api/types'
import { cn } from '@/lib/utils'

type ActionStatus = 'idle' | 'busy' | 'done' | 'dismissed'
interface ActionState { action: ManagerChatAction; status: ActionStatus; message?: string; error?: string }
interface Item { role: 'user' | 'assistant'; content: string; actions?: ActionState[]; error?: boolean }

const HISTORY = new Map<string, Item[]>()

/** for tests */
export const resetManagerChatHistory = () => HISTORY.clear()

const SUGGESTIONS = ['Why did this happen?', 'What would you do?', 'What happens if I resume it?']

/**
 * Discuss on a manager item (docs/manager.md): the run chat with the manager's analysis, its options and the problem's
 * events already loaded. The chat only proposes actions of the manager's catalog; nothing runs until the owner confirms
 * a card, and then it is applied (and logged) like a click on one of the item's buttons.
 */
export function ManagerChat({ repo, problemKey, onApplied, onClose }: { repo: string; problemKey: string; onApplied?: (message: string) => void; onClose: () => void }) {
  const qc = useQueryClient()
  const autoFocusOk = useAutoFocus()
  // the history survives a remount of the row (its id changes with a new decision), keyed by problem
  const histKey = `${repo}:${problemKey}`
  const [items, setItemsState] = useState<Item[]>(() => HISTORY.get(histKey) ?? [])
  const setItems = (f: (cur: Item[]) => Item[]) => setItemsState((cur) => { const next = f(cur); HISTORY.set(histKey, next); return next })
  const [draft, setDraft] = useState('')
  const endRef = useRef<HTMLDivElement>(null)
  const chat = useMutation({ mutationFn: (messages: RunChatMessage[]) => api.managerChat(repo, problemKey, { messages }) })
  const act = useMutation({ mutationFn: (a: ManagerChatAction) => api.managerAct(repo, problemKey, { action: a.action, params: a.params, label: a.label }) })

  useEffect(() => { endRef.current?.scrollIntoView?.({ block: 'end' }) }, [items, chat.isPending])

  /** `again`: resend the last message; the failed answer is dropped first, and the message is not added twice. */
  const send = (text: string, again = false) => {
    const message = text.trim()
    if (!message || chat.isPending) return
    const base = items.filter((i) => !i.error)
    const history: RunChatMessage[] = [...(again ? base.slice(0, -1) : base), { role: 'user' as const, content: message }].map(({ role, content }) => ({ role, content }))
    if (again) setItems((cur) => cur.filter((i) => !i.error))
    else setItems((cur) => [...cur, { role: 'user', content: message }])
    setDraft('')
    chat.mutate(history, {
      onSuccess: (res) => setItems((cur) => [...cur, { role: 'assistant', content: res.reply, actions: res.actions.map((action) => ({ action, status: 'idle' as const })) }]),
      onError: (e) => setItems((cur) => [...cur, { role: 'assistant', content: e instanceof Error ? e.message : 'The chat failed.', error: true }]),
    })
  }
  const { onKeyDown: composerKeys } = useComposerKeys(() => send(draft))

  const patch = (idx: number, ai: number, next: Partial<ActionState>) =>
    setItems((cur) => cur.map((it, i) => (i !== idx ? it : { ...it, actions: it.actions?.map((a, j) => (j === ai ? { ...a, ...next } : a)) })))

  const confirm = (idx: number, ai: number, action: ManagerChatAction) => {
    patch(idx, ai, { status: 'busy', error: undefined })
    act.mutate(action, {
      onSuccess: (res) => {
        patch(idx, ai, { status: 'done', message: res.message })
        toast.success(res.message || 'Done')
        if (onApplied) onApplied(res.message || 'Done')
        else void qc.invalidateQueries({ queryKey: qk.attention })
      },
      onError: (e) => patch(idx, ai, { status: 'idle', error: e instanceof Error ? e.message : 'Could not do that' }),
    })
  }

  return (
    <div className="flex flex-col overflow-hidden rounded-xl border bg-card" data-testid="manager-chat">
      <header className="flex items-center gap-2 border-b px-3 py-2">
        <BotIcon className="size-4 text-muted-foreground" aria-hidden />
        <h3 className="text-sm font-medium">Discuss this suggestion</h3>
        <Button variant="ghost" size="icon-sm" className="ml-auto" onClick={onClose} aria-label="Close chat"><XIcon /></Button>
      </header>
      <div role="log" aria-live="polite" aria-label="Conversation" className="flex max-h-[min(24rem,55dvh)] min-h-20 flex-col gap-3 overflow-y-auto p-3">
        {items.length === 0 && (
          <div className="space-y-2">
            <p className="text-sm text-muted-foreground">The manager&apos;s analysis, its options and what happened so far are loaded. Anything that changes something asks you first.</p>
            <div className="flex flex-wrap gap-1.5">
              {SUGGESTIONS.map((s) => <Button key={s} variant="outline" size="xs" onClick={() => send(s)} disabled={chat.isPending}>{s}</Button>)}
            </div>
          </div>
        )}
        {items.map((it, idx) => (
          <div key={idx} className={cn('flex flex-col gap-2', it.role === 'user' ? 'items-end' : 'items-start')}>
            <div
              className={cn('max-w-[92%] whitespace-pre-wrap break-words rounded-xl px-3 py-2 text-sm',
                it.role === 'user' ? 'bg-primary text-primary-foreground' : it.error ? 'border border-destructive/40 bg-destructive/10 text-destructive' : 'bg-muted')}
              role={it.error ? 'alert' : undefined}
            >
              {it.content}
            </div>
            {it.role === 'assistant' && !it.error && <PublishPageButton repo={repo} markdown={it.content} />}
            {it.error && idx > 0 && items[idx - 1]?.role === 'user' && (
              <Button variant="outline" size="xs" data-testid="manager-chat-retry" onClick={() => send(items[idx - 1].content, true)} disabled={chat.isPending}>Try again</Button>
            )}
            {it.actions?.map((a, ai) => <ActionCard key={ai} state={a} onConfirm={() => confirm(idx, ai, a.action)} onDismiss={() => patch(idx, ai, { status: 'dismissed' })} />)}
          </div>
        ))}
        {chat.isPending && (
          <p className="flex items-center gap-2 text-sm text-muted-foreground" role="status">
            <LoaderCircleIcon className="size-4 animate-spin" aria-hidden /> Thinking…
          </p>
        )}
        <div ref={endRef} />
      </div>
      <form className="flex items-end gap-2 border-t p-2" onSubmit={(e) => { e.preventDefault(); send(draft) }}>
        <Textarea
          value={draft} onChange={(e) => setDraft(e.target.value)} aria-label="Message" rows={1} autoFocus={autoFocusOk} placeholder="Ask about this problem…"
          onKeyDown={composerKeys}
          className="max-h-32 min-h-9 flex-1 resize-none"
        />
        <Button type="submit" size="icon" disabled={!draft.trim() || chat.isPending} aria-label="Send"><SendIcon /></Button>
      </form>
    </div>
  )
}

/** "send_back" -> "Send back" */
function actionName(id: string): string {
  const t = id.replace(/_/g, ' ')
  return t.charAt(0).toUpperCase() + t.slice(1)
}

/** The action's parameters as short readable lines: what the owner confirms. */
function paramLines(params: Record<string, unknown> | undefined): [string, string][] {
  return Object.entries(params ?? {}).slice(0, 5).map(([k, v]) => {
    const t = typeof v === 'string' ? v : JSON.stringify(v)
    return [k, t.length > 200 ? `${t.slice(0, 200)}…` : t]
  })
}

function ActionCard({ state, onConfirm, onDismiss }: { state: ActionState; onConfirm: () => void; onDismiss: () => void }) {
  const { action, status } = state
  if (status === 'dismissed') return null
  const params = paramLines(action.params)
  return (
    <div className="w-full max-w-[92%] rounded-lg border border-dashed bg-background p-3 text-sm" data-testid="manager-chat-action">
      <p className="font-medium">{action.label || actionName(action.action)}</p>
      <p className="text-xs text-muted-foreground">{actionName(action.action)}</p>
      {params.length > 0 && (
        <ul className="mt-1 space-y-0.5 text-xs" data-testid="manager-chat-params">
          {params.map(([k, v]) => <li key={k} className="break-words"><span className="text-muted-foreground">{k.replace(/_/g, ' ')}:</span> {v}</li>)}
        </ul>
      )}
      {state.error && <p className="mt-1 text-xs text-destructive" role="alert">{state.error}</p>}
      <div className="mt-2 flex flex-wrap items-center gap-2">
        {status === 'done' ? (
          <p className="flex items-center gap-1.5 text-xs text-muted-foreground"><CheckIcon className="size-3.5 text-status-ok-text" aria-hidden /> {state.message || 'Done'}</p>
        ) : (
          <>
            <Button size="xs" onClick={onConfirm} disabled={status === 'busy'} data-testid="manager-chat-confirm">
              {status === 'busy' ? <LoaderCircleIcon className="animate-spin" /> : <CheckIcon />} Do it
            </Button>
            <Button size="xs" variant="ghost" onClick={onDismiss} disabled={status === 'busy'}>Not this</Button>
          </>
        )}
      </div>
    </div>
  )
}
