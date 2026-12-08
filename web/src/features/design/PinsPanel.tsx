// The pins of one demo version: the draft of a pin just dropped, then the list with status chips and resolve / reopen.
import { useEffect, useRef, useState } from 'react'
import { CheckIcon, MapPinIcon, RotateCcwIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import type { FindingSeverity, Pin } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { BringSelect } from './BringSelect'
import { SEVERITY_LABEL, SOURCE_LABEL, STATUS_LABEL, type PinClick } from './pins'

const CHIP: Record<Pin['status'], string> = {
  open: 'bg-brand/12 text-brand',
  resolved: 'bg-muted text-muted-foreground',
  applied: 'bg-status-ok/15 text-status-ok-text',
  lost: 'bg-status-fail/10 text-status-fail-text',
  proposed: 'bg-status-warn/15 text-status-warn-text',
  dismissed: 'bg-muted text-muted-foreground',
  deferred: 'bg-muted text-muted-foreground',
}

export const SEVERITY_CHIP: Record<FindingSeverity, string> = {
  blocking: 'bg-status-fail/10 text-status-fail-text',
  should_fix: 'bg-status-warn/15 text-status-warn-text',
  nice_to_have: 'bg-muted text-muted-foreground',
}

function Draft({ click, saving, onSave, onCancel, bringChoices }: {
  click: PinClick; saving: boolean; onSave: (text: string, bring?: string) => void; onCancel: () => void
  bringChoices: { id: string; label: string }[]
}) {
  const [text, setText] = useState('')
  const [bring, setBring] = useState('')
  const ref = useRef<HTMLDivElement>(null)
  // on a phone the pins panel sits far below the demo: bring the draft into view when a pin is dropped
  useEffect(() => { ref.current?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' }) }, [click])
  return (
    <div ref={ref} data-testid="pin-draft" className="space-y-2 rounded-lg border border-brand/40 bg-brand/5 p-3">
      <p className="truncate text-xs text-muted-foreground" title={click.selector}>
        New pin on <code className="break-all font-mono">{click.label || click.selector}</code>
      </p>
      <Textarea
        autoFocus data-testid="pin-draft-text" aria-label="Pin comment" value={text} maxLength={1000} rows={3}
        placeholder="What should change here?" onChange={(e) => setText(e.target.value)}
      />
      {bringChoices.length > 0 && <BringSelect value={bring} choices={bringChoices} onChange={setBring} />}
      <div className="flex justify-end gap-2">
        <Button variant="ghost" size="sm" className="max-md:h-11" onClick={onCancel}>Cancel</Button>
        <Button size="sm" className="max-md:h-11" data-testid="pin-draft-save" disabled={saving || !text.trim()} onClick={() => onSave(text.trim(), bring || undefined)}>
          Add pin
        </Button>
      </div>
    </div>
  )
}

export function PinsPanel({ pins, loading, error, editable, draft, saving, focused, onFocus, onSaveDraft, onCancelDraft, onToggle, bringChoices = [], blocked }: {
  pins: Pin[]; loading: boolean; error: string | null
  /** pins can be added and resolved only on the version you can still change (the latest one) */
  editable: boolean
  draft: PinClick | null; saving: boolean; focused: string | null
  onFocus: (id: string) => void; onSaveDraft: (text: string, bring?: string) => void; onCancelDraft: () => void
  onToggle: (pin: Pin) => void
  /** the other built options of this round: a pin can ask to bring an idea over from one of them */
  bringChoices?: { id: string; label: string }[]
  /** why nothing can be changed here, when it is not just an old version */
  blocked?: 'needsPick' | 'archived'
}) {
  return (
    <section aria-label="Pins" data-testid="pins-panel" className="space-y-2.5 rounded-xl border bg-card p-3.5">
      <h2 className="flex items-center gap-2 text-sm font-semibold">
        <MapPinIcon className="size-4 text-muted-foreground" aria-hidden /> Pins
        <span className="text-xs font-normal text-muted-foreground tabular-nums">{pins.length}</span>
      </h2>
      {draft && <Draft click={draft} saving={saving} onSave={onSaveDraft} onCancel={onCancelDraft} bringChoices={bringChoices} />}
      {error ? (
        <p role="alert" className="text-sm text-status-fail-text">{error}</p>
      ) : loading ? (
        <div className="h-10 animate-pulse rounded-lg bg-muted/50" aria-busy="true" />
      ) : pins.length === 0 && !draft ? (
        <p data-testid="pins-empty" className="text-sm text-muted-foreground">
          {editable ? 'No pins yet. Turn on “Add pins”, then click a spot in the demo.' : blocked === 'needsPick' ? 'No pins yet. Pick this option to add pins.' : blocked === 'archived' ? 'No pins. Earlier round: view only.' : 'No pins on this version.'}
        </p>
      ) : (
        <ol className="space-y-2">
          {pins.map((p, i) => (
            <li
              key={p.id} data-testid={`pin-${p.id}`}
              className={cn('rounded-lg border p-2.5 text-sm', focused === p.id && 'border-brand ring-1 ring-brand/40', p.status !== 'open' && p.status !== 'proposed' && 'opacity-80')}
            >
              <div className="flex items-start gap-2">
                <button
                  type="button" onClick={() => onFocus(p.id)} aria-label={`Show pin ${i + 1} in the demo`}
                  className="grid size-6 shrink-0 place-items-center rounded-full bg-brand text-xs font-semibold text-brand-foreground max-md:size-11"
                >
                  {i + 1}
                </button>
                <div className="min-w-0 flex-1 space-y-1">
                  {p.source && p.source !== 'user' && (
                    <p className="flex flex-wrap items-center gap-1.5 text-xs" data-testid={`pin-source-${p.id}`}>
                      <span className="font-medium text-muted-foreground">{SOURCE_LABEL[p.source]}</span>
                      {p.severity && (
                        <span className={cn('rounded-full px-2 py-0.5 font-medium', SEVERITY_CHIP[p.severity])}>{SEVERITY_LABEL[p.severity]}</span>
                      )}
                    </p>
                  )}
                  <p className="break-words">{p.text || <span className="text-muted-foreground">(no comment)</span>}</p>
                </div>
                <span className={cn('shrink-0 rounded-full px-2 py-0.5 text-xs font-medium', CHIP[p.status])} data-testid={`pin-status-${p.id}`}>
                  {STATUS_LABEL[p.status]}
                </span>
              </div>
              {p.reason && <p className="mt-1.5 pl-8 text-xs text-muted-foreground" data-testid={`pin-reason-${p.id}`}>{p.reason}</p>}
              {p.bring_from && <p className="mt-1 pl-8 text-xs text-muted-foreground" data-testid={`pin-bring-${p.id}`}>Bring an idea over from Option {p.bring_from.option.toUpperCase()}</p>}
              {p.carried_from && <p className="mt-1 pl-8 text-xs text-muted-foreground">Carried over from {p.carried_from.replace('/', ' · ')}</p>}
              {editable && (p.status === 'open' || p.status === 'resolved') && (p.source ?? 'user') === 'user' && (
                <div className="mt-1.5 pl-8">
                  <Button
                    variant="ghost" size="sm" className="-ml-2 max-md:h-11" data-testid={`pin-toggle-${p.id}`} onClick={() => onToggle(p)}
                  >
                    {p.status === 'open' ? <><CheckIcon /> Resolve</> : <><RotateCcwIcon /> Reopen</>}
                  </Button>
                </div>
              )}
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}
