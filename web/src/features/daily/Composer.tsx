import { useRef, useState } from 'react'
import { ArrowUpIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { useComposerKeys } from '@/lib/composer-keys'
import type { DailyParticipant } from '@/lib/api/types'
import { mentionOf } from './lib'

/** The box to post to the daily. `@` suggests the participants (inserts `@Agent #n`). Disabled once the daily is over. */
export function Composer({ participants, disabled, disabledNote, onSend }: {
  participants: DailyParticipant[]
  disabled?: boolean
  disabledNote?: string
  onSend: (text: string) => Promise<void>
}) {
  const [text, setText] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const ref = useRef<HTMLTextAreaElement>(null)
  const mention = /(?:^|\s)@(\S*)$/.exec(text)
  const suggestions = mention ? participants.filter((p) => mentionOf(p).toLowerCase().includes(`@${mention[1].toLowerCase()}`)).slice(0, 5) : []

  const send = async () => {
    const t = text.trim()
    if (!t || sending || disabled) return
    setSending(true)
    setError(null)
    try {
      await onSend(t)
      setText('')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not send. Try again.')
    } finally {
      setSending(false)
      ref.current?.focus()
    }
  }
  const { coarse, onKeyDown } = useComposerKeys(() => void send())

  if (disabled) {
    return <div className="border-t bg-background px-4 py-3 text-center text-sm text-muted-foreground" data-testid="daily-composer-off">{disabledNote ?? 'The daily has ended.'}</div>
  }
  return (
    <div className="border-t bg-background px-4 py-3">
      <div className="relative mx-auto max-w-3xl">
        {suggestions.length > 0 && (
          <ul role="listbox" aria-label="Agents" className="absolute bottom-full mb-1 w-full overflow-hidden rounded-lg border bg-popover shadow-md" data-testid="daily-mentions">
            {suggestions.map((p) => (
              <li key={p.key} role="option" aria-selected="false">
                <button
                  type="button" className="flex min-h-11 w-full items-center gap-2 px-3 text-left text-sm hover:bg-muted md:min-h-9"
                  onClick={() => { setText((t) => t.replace(/@\S*$/, `${mentionOf(p)} `)); ref.current?.focus() }}
                >
                  <span className="font-medium">{mentionOf(p)}</span><span className="truncate text-muted-foreground">{p.title}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
        <div className="flex items-end gap-2 rounded-xl border bg-card p-1.5 focus-within:ring-3 focus-within:ring-ring/50">
          <textarea
            ref={ref} value={text} rows={1} aria-label="Message to the daily" data-testid="daily-composer" placeholder="Ask the scrum master or an agent…"
            onChange={(e) => setText(e.target.value)} onKeyDown={onKeyDown} maxLength={4000}
            className="max-h-40 min-h-9 flex-1 resize-none bg-transparent px-2 py-1.5 text-base outline-none md:text-sm"
          />
          <Button type="button" size="icon-lg" aria-label="Send" data-testid="daily-send" disabled={!text.trim() || sending} onClick={() => void send()} className="max-md:size-11">
            <ArrowUpIcon />
          </Button>
        </div>
        {error && <p role="alert" className="mt-1 text-sm text-destructive" data-testid="daily-send-error">{error}</p>}
        <p className="mt-1 hidden text-xs text-muted-foreground md:block">
          Type @ to address an agent. {coarse ? 'Return adds a line.' : 'Enter sends, Shift+Enter adds a line.'}
        </p>
      </div>
    </div>
  )
}
