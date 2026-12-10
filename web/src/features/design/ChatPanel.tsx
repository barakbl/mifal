// The side chat about one version of a demo. A message you send is also a suggestion on the changes list: it is sent by
// "Apply changes" only once you approve it there.
import { useEffect, useRef, useState } from 'react'
import { CircleAlertIcon, MessageSquareIcon, SendIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import type { ChatMessage } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { BringSelect } from './BringSelect'

export function ChatPanel({ messages, loading, error, editable, sending, paused, onSend, bringChoices = [], blocked }: {
  messages: ChatMessage[]; loading: boolean; error: string | null; editable: boolean
  sending: boolean
  /** the last message was kept but the budget is used up, so nobody answered */
  paused: boolean
  /** `done` is called once the message was stored, so a failed send keeps the typed text */
  onSend: (text: string, done: () => void, bring?: string) => void
  /** the other built options of this round: a message can bring an idea over from one of them */
  bringChoices?: { id: string; label: string }[]
  /** why nothing can be changed here, when it is not just an old version */
  blocked?: 'needsPick' | 'archived'
}) {
  const [text, setText] = useState('')
  const [bring, setBring] = useState('')
  const end = useRef<HTMLDivElement>(null)
  useEffect(() => { end.current?.scrollIntoView?.({ block: 'nearest' }) }, [messages.length, sending])
  const submit = () => {
    const t = text.trim()
    if (!t || sending) return
    onSend(t, () => { setText(''); setBring('') }, bring && bringChoices.some((c) => c.id === bring) ? bring : undefined)
  }
  return (
    <section aria-label="Chat" data-testid="chat-panel" className="space-y-2.5 rounded-xl border bg-card p-3.5">
      <h2 className="flex items-center gap-2 text-sm font-semibold"><MessageSquareIcon className="size-4 text-muted-foreground" aria-hidden /> Chat</h2>
      <div className="max-h-72 space-y-2 overflow-y-auto" role="log" aria-live="polite">
        {error ? <p role="alert" className="text-sm text-status-fail-text">{error}</p>
          : loading ? <div className="h-10 animate-pulse rounded-lg bg-muted/50" aria-busy="true" />
          : messages.length === 0 ? (
            <p data-testid="chat-empty" className="text-sm text-muted-foreground">
              Ask about this version or describe a change. Your messages join the changes list as suggestions: approve one there to apply it.
            </p>
          ) : messages.map((m) => (
            <div key={m.id} data-testid={`chat-${m.id}`} className={cn('flex flex-col gap-0.5', m.role === 'user' ? 'items-end' : 'items-start')}>
              <p className={cn('max-w-[90%] whitespace-pre-wrap break-words rounded-xl px-3 py-2 text-sm', m.role === 'user' ? 'bg-brand text-brand-foreground' : 'bg-muted')}>
                {m.text}
              </p>
              {m.bring_from && <span data-testid={`chat-bring-${m.id}`} className="text-xs text-muted-foreground">from Option {m.bring_from.option.toUpperCase()}</span>}
              {m.role === 'user' && (
                <span className="text-xs text-muted-foreground">On the changes list</span>
              )}
            </div>
          ))}
        {sending && <p className="text-xs text-muted-foreground" data-testid="chat-sending">Thinking…</p>}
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
            onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); submit() } }}
          />
          <Button size="icon" className="max-md:size-11" data-testid="chat-send" aria-label="Send" disabled={!text.trim() || sending} onClick={submit}>
            <SendIcon />
          </Button>
        </div>
        </div>
      ) : (
        <p data-testid="chat-blocked" className="text-xs text-muted-foreground">
          {blocked === 'needsPick' ? 'Pick this option to chat and pin.' : blocked === 'archived' ? 'Earlier round: view only.' : 'Chat about the latest version to change it.'}
        </p>
      )}
    </section>
  )
}
