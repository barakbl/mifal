// The small box next to the element picked in the focus view's inspector: a note and two actions. Ask puts the element into
// a chat message; Request change makes an `approved` item on the changes list at that element. Both can bring an idea over
// from another built option (its files go to the agent, read only).
import { useAutoFocus } from '@/hooks/use-mobile'
import { Hint } from '@/components/hint'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { MessageCircleQuestionIcon, MapPinIcon, XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { BringSelect } from './BringSelect'
import { boxAnchor, type PinClick } from './pins'

export function InspectorBox({ click, frame, docked, busy, canRequest, bringChoices = [], onAsk, onRequest, onClose }: {
  click: PinClick
  /** the frame's rectangle in the page (scaled and offset); null before it is known */
  frame: DOMRect | null
  /** on a phone the box sits above the bottom sheet instead of next to the element */
  docked: boolean
  busy: boolean
  /** the version can still be changed: Request change is available */
  canRequest: boolean
  /** the other built options of the round: the note can bring an idea over from one of them */
  bringChoices?: { id: string; label: string }[]
  onAsk: (text: string, bring?: string) => void
  onRequest: (text: string, bring?: string) => void
  onClose: () => void
}) {
  const autoFocusOk = useAutoFocus()
  const [text, setText] = useState('')
  const [bring, setBring] = useState('')
  const ref = useRef<HTMLDivElement>(null)
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null)
  useEffect(() => { setText(''); setBring('') }, [click])
  useLayoutEffect(() => {
    if (docked || !click.box || !frame || !ref.current) { setPos(null); return }
    const size = { width: ref.current.offsetWidth, height: ref.current.offsetHeight }
    setPos(boxAnchor(click.box, frame, { width: window.innerWidth, height: window.innerHeight }, size))
  }, [click, frame, docked])
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
  const t = text.trim()
  const from = bring && bringChoices.some((c) => c.id === bring) ? bring : undefined
  const style = docked ? undefined : pos ? { left: pos.left, top: pos.top } : { left: 8, top: 8, visibility: 'hidden' as const }
  return (
    <div
      ref={ref} role="dialog" aria-label="Element" data-testid="inspector-box" style={style}
      className={docked
        ? 'fixed inset-x-2 bottom-14 z-40 space-y-2 rounded-xl border bg-card p-3 shadow-lg'
        : 'fixed z-40 w-72 space-y-2 rounded-xl border bg-card p-3 shadow-lg'}
    >
      <div className="flex items-start gap-2">
        <p className="min-w-0 flex-1 truncate text-xs text-muted-foreground"><Hint text={click.selector}>
          <code className="font-mono" data-testid="inspector-target">{click.label || click.text || click.selector}</code>
        </Hint></p>
        <Button variant="ghost" size="icon" className="-mt-1 -mr-1 size-8 max-md:size-11" aria-label="Close" data-testid="inspector-close" onClick={onClose}><XIcon /></Button>
      </div>
      <Textarea
        autoFocus={autoFocusOk} aria-label="Your note" data-testid="inspector-text" value={text} rows={2} maxLength={1000}
        placeholder="A question, or what should change here…" onChange={(e) => setText(e.target.value)}
      />
      {canRequest && bringChoices.length > 0 && <BringSelect value={bring} choices={bringChoices} onChange={setBring} />}
      <div className="flex flex-wrap justify-end gap-2">
        <Button variant="outline" size="sm" className="max-md:h-11" data-testid="inspector-ask" disabled={busy || !t} onClick={() => onAsk(t, from)}>
          <MessageCircleQuestionIcon /> Ask
        </Button>
        <Button size="sm" className="max-md:h-11" data-testid="inspector-request" disabled={busy || !t || !canRequest} onClick={() => onRequest(t, from)}>
          <MapPinIcon /> Request change
        </Button>
      </div>
    </div>
  )
}
