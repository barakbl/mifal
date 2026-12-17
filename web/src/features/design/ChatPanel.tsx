// The chat about one version of a demo. A message adds nothing to the changes list. When the agent proposes changes, each
// shows as one editable line with "Add to changes" (a `proposed` item); nothing is added without the click.
import { useComposerKeys } from '@/lib/composer-keys'
import { useEffect, useRef, useState } from 'react'
import { CircleAlertIcon, MessageSquareIcon, PencilIcon, SendIcon, SparklesIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { Input } from '@/components/ui/input'
import type { ChatMessage, ChatSuggestion } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { useRepoId } from '@/lib/repo'
import { PublishPageButton } from '@/features/publish/PublishPageButton'
import { BringSelect } from './BringSelect'

function elementChip(m: ChatMessage): string | null {
  const el = m.element
  if (!el) return null
  const where = [el.screen, el.state].filter(Boolean).join(' · ')
  return [el.label || el.text || el.selector, where, el.viewport === '360' ? 'phone' : 'desktop', el.theme].filter(Boolean).join(' · ')
}

/** One suggestion: an editable line and "Add to changes". Added ones show as added. */
function Suggestion({ id, s, bringLabel, canAdd, adding, onAdd }: {
  id: string; s: ChatSuggestion; bringLabel?: string; canAdd: boolean; adding: boolean; onAdd: (text: string) => void
}) {
  const [text, setText] = useState(s.text)
  const added = !!s.added
  const line = useRef<HTMLInputElement>(null)
  const where = [s.screen, s.state].filter(Boolean).join(' · ')
  return (
    <div data-testid={`suggestion-${id}`} className="w-full space-y-1.5 rounded-lg border border-brand/30 bg-card p-2">
      <p className="flex items-center gap-1.5 text-xs font-semibold"><SparklesIcon className="size-3.5 text-brand" aria-hidden /> Suggested change</p>
      {where && <p className="text-xs text-muted-foreground">{where}</p>}
      {s.bring_from && (
        <p className="text-xs text-muted-foreground" data-testid={`suggestion-bring-${id}`}>
          Brings an idea over from {bringLabel ?? `Option ${s.bring_from.option.toUpperCase()}`}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Input
          ref={line} aria-label="Suggested change" data-testid={`suggestion-text-${id}`} value={text} maxLength={1000} disabled={added}
          className="min-w-0 flex-1 max-md:h-11" onChange={(e) => setText(e.target.value)}
        />
        <Button
          size="sm" variant={added ? 'ghost' : 'outline'} className="shrink-0 max-md:h-11" data-testid={`suggestion-add-${id}`}
          disabled={added || !canAdd || adding || !text.trim()} onClick={() => onAdd(text.trim())}
        >
          {added ? 'Added' : 'Add to changes'}
        </Button>
        {!added && (
          <Button size="sm" variant="ghost" className="shrink-0 max-md:h-11" data-testid={`suggestion-edit-${id}`} onClick={() => line.current?.focus()}>
            <PencilIcon /> Edit first
          </Button>
        )}
      </div>
    </div>
  )
}

export function ChatPanel({ messages, loading, error, editable, sending, paused, onSend, bringChoices = [], blocked, prompts = [], onAddSuggestion, addingSuggestion = false, className }: {
  messages: ChatMessage[]; loading: boolean; error: string | null; editable: boolean
  sending: boolean
  /** the last message was kept but the budget is used up, so nobody answered */
  paused: boolean
  /** `done` is called once the message was stored, so a failed send keeps the typed text */
  onSend: (text: string, done: () => void, bring?: string) => void
  /** the other built options of this round: a message can bring an idea over from one of them */
  bringChoices?: { id: string; label: string }[]
  /** why nothing can be changed here, when it is not just an old version (`pickFirst`: the studio's chat, no option picked) */
  blocked?: 'needsPick' | 'pickFirst' | 'archived' | 'noVersion'
  /** example prompts shown while the chat is empty; a click sends one */
  prompts?: string[]
  /** "Add to changes" on suggestion `index` of an assistant message, with the line as edited */
  onAddSuggestion?: (message: ChatMessage, index: number, text: string) => void
  addingSuggestion?: boolean
  className?: string
}) {
  const repo = useRepoId()
  const [text, setText] = useState('')
  const [bring, setBring] = useState('')
  const end = useRef<HTMLDivElement>(null)
  useEffect(() => { end.current?.scrollIntoView?.({ block: 'nearest' }) }, [messages.length, sending])
  const submit = () => {
    const t = text.trim()
    if (!t || sending) return
    onSend(t, () => { setText(''); setBring('') }, bring && bringChoices.some((c) => c.id === bring) ? bring : undefined)
  }
  const { onKeyDown: composerKeys } = useComposerKeys(() => submit())
  return (
    <section aria-label="Chat" data-testid="chat-panel" data-tour="chat" className={cn('space-y-2.5 rounded-xl border bg-card p-3.5', className)}>
      <h2 className="flex items-center gap-2 text-sm font-semibold"><MessageSquareIcon className="size-4 text-muted-foreground" aria-hidden /> Chat</h2>
      <div className="max-h-72 space-y-2 overflow-y-auto" role="log" aria-live="polite">
        {error ? <p role="alert" className="text-sm text-status-fail-text">{error}</p>
          : loading ? <div className="h-10 animate-pulse rounded-lg bg-muted/50" aria-busy="true" />
          : messages.length === 0 ? (
            <div data-testid="chat-empty" className="space-y-2">
              <p className="text-sm font-medium">Ask about this step</p>
              <p className="text-sm text-muted-foreground">Ask about this version or describe a change. Nothing joins the changes list until you add it.</p>
              {prompts.length > 0 && (
                <ul className="flex flex-col items-start gap-1.5" aria-label="Example prompts">
                  {prompts.map((p) => (
                    <li key={p} className="max-w-full">
                      <button
                        type="button" data-testid="chat-prompt" disabled={!editable || sending} onClick={() => onSend(p, () => undefined)}
                        className="min-h-9 max-w-full rounded-full border bg-background px-3 py-1.5 text-left text-sm outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50 max-md:min-h-11"
                      >
                        {p}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ) : messages.map((m) => (
            <div key={m.id} data-testid={`chat-${m.id}`} className={cn('flex flex-col gap-0.5', m.role === 'user' ? 'items-end' : 'items-start')}>
              <p className={cn('max-w-[90%] whitespace-pre-wrap break-words rounded-xl px-3 py-2 text-sm', m.role === 'user' ? 'bg-brand text-brand-foreground' : 'bg-muted')}>
                {m.text}
              </p>
              {m.role !== 'user' && <PublishPageButton repo={repo} markdown={m.text} />}
              {m.bring_from && <span data-testid={`chat-bring-${m.id}`} className="text-xs text-muted-foreground">from {bringChoices.find((c) => c.id === m.bring_from!.option)?.label ?? `Option ${m.bring_from.option.toUpperCase()}`}</span>}
              {elementChip(m) && <span data-testid={`chat-element-${m.id}`} className="max-w-[90%] truncate text-xs text-muted-foreground">About: {elementChip(m)}</span>}
              {(m.suggestions ?? []).map((sg, i) => (
                <Suggestion
                  key={`${m.id}-${i}`} id={`${m.id}-${i}`} s={sg} canAdd={editable && !!onAddSuggestion} adding={addingSuggestion}
                  bringLabel={sg.bring_from ? bringChoices.find((c) => c.id === sg.bring_from!.option)?.label : undefined}
                  onAdd={(text) => onAddSuggestion?.(m, i, text)}
                />
              ))}
            </div>
          ))}
        {sending && (
          <div role="status" aria-label="Answering" data-testid="chat-sending" className="flex w-fit items-center gap-1 rounded-xl bg-muted px-3 py-2.5">
            {[0, 1, 2].map((i) => <span key={i} className="size-1.5 animate-pulse rounded-full bg-muted-foreground motion-reduce:animate-none" style={{ animationDelay: `${i * 150}ms` }} />)}
          </div>
        )}
        <div ref={end} />
      </div>
      {paused && (
        <p role="alert" data-testid="chat-paused" className="flex items-start gap-2 text-sm text-status-fail-text">
          <CircleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden /> The run budget is used up, so nobody answered. Your message is kept.
        </p>
      )}
      {editable ? (
        <div className="space-y-2">
        {bringChoices.length > 0 && <BringSelect value={bring} choices={bringChoices} onChange={setBring} />}
        <div className="flex items-end gap-2">
          <Textarea
            data-testid="chat-input" aria-label="Message" value={text} rows={2} maxLength={4000} placeholder="Ask or describe a change…"
            onChange={(e) => setText(e.target.value)}
            onKeyDown={composerKeys}
          />
          <Button size="icon" className="max-md:size-11" data-testid="chat-send" aria-label="Send" disabled={!text.trim() || sending} onClick={submit}>
            <SendIcon />
          </Button>
        </div>
        </div>
      ) : (
        <p data-testid="chat-blocked" className="text-xs text-muted-foreground">
          {blocked === 'noVersion' ? 'Chat opens once an option is built.' : blocked === 'needsPick' ? 'Pick this option to chat and pin.'
            : blocked === 'pickFirst' ? 'Pick one of the options to chat: the chat is about the picked one.' : blocked === 'archived' ? 'Earlier round: view only.' : 'Chat about the latest version to change it.'}
        </p>
      )}
    </section>
  )
}
