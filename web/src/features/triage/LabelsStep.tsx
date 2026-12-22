import { useId, useState } from 'react'
import { PlusIcon, XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Kbd } from '@/components/ui/kbd'
import { cn } from '@/lib/utils'
import { useRepoLabels } from './hooks'
import { filterLabels, isNewLabel, validLabel } from './lib'

interface Option { name: string; color: string | null; isNew: boolean }

const dotColor = (c: string | null) => (c && /^[0-9a-f]{6}$/i.test(c) ? `#${c}` : undefined)

/**
 * The labels step. The label box is a combobox over the repo's existing GitHub labels (fetched once per session): arrows
 * and Enter pick, a name no label has is offered as a new one. Its keys are its own (the page hotkeys ignore inputs):
 * Esc leaves the box, Enter on an empty box does what Enter does outside it (save or continue).
 */
export function LabelsStep({ repo, labels, suggested, onChange, onPrimary, onSecondary }: {
  repo: string
  labels: string[]
  suggested: string[]
  onChange: (l: string[]) => void
  /** Enter on an empty box */
  onPrimary: () => void
  /** Shift+Enter on an empty box */
  onSecondary?: () => void
}) {
  const listId = useId()
  const [text, setText] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const [focused, setFocused] = useState(false)
  const [active, setActive] = useState(0)
  const repoLabels = useRepoLabels(repo)
  const all = repoLabels.data?.labels
  const toggle = (l: string) => onChange(labels.includes(l) ? labels.filter((x) => x !== l) : [...labels, l])

  const typed = validLabel(text)
  const options: Option[] = []
  if (all && text.trim()) {
    if (typed.ok && isNewLabel(all, text)) options.push({ name: typed.label, color: null, isNew: true })
    for (const l of filterLabels(all, text, labels)) options.push({ name: l.name, color: l.color, isNew: false })
  }
  const open = focused && options.length > 0
  const current = Math.min(active, Math.max(options.length - 1, 0))

  const reset = () => { setText(''); setActive(0); setProblem(null) }
  const add = (raw: string) => {
    const v = validLabel(raw)
    if (!v.ok) return setProblem(v.reason)
    reset()
    if (!labels.includes(v.label)) onChange([...labels, v.label])
  }

  const onKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.nativeEvent.isComposing) return
    if (e.key === 'Escape') {
      e.stopPropagation()
      e.currentTarget.blur() // leave the box; the next Esc, outside it, goes back to the list
    } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      if (!options.length) return
      e.preventDefault()
      setActive((e.key === 'ArrowDown' ? current + 1 : current - 1 + options.length) % options.length)
    } else if (e.key === 'Enter') {
      e.preventDefault()
      if (!text.trim()) return e.shiftKey && onSecondary ? onSecondary() : onPrimary()
      if (open && options[current]) add(options[current].name)
      else add(text)
    }
  }

  const typedLabels = labels.filter((l) => !suggested.includes(l))
  const chip = (on: boolean) => cn('inline-flex min-h-9 items-center gap-1 rounded-full px-3 text-sm ring-1 ring-inset outline-none focus-visible:ring-2 focus-visible:ring-ring', on ? 'bg-foreground text-background ring-foreground' : 'bg-card ring-border hover:bg-muted')
  return (
    <div className="flex flex-col gap-3">
      <div>
        <h2 className="text-base font-semibold">Labels</h2>
        <p className="mt-1 text-sm text-muted-foreground">Optional. They are added on GitHub when you save.</p>
      </div>
      {suggested.length > 0 && (
        <div role="group" aria-label="Labels from the ticket" className="flex flex-wrap gap-2">
          {suggested.map((l, i) => (
            <button key={l} type="button" aria-pressed={labels.includes(l)} data-testid="triage-label-chip" onClick={() => toggle(l)} className={chip(labels.includes(l))}>{l}{i < 9 && <Kbd data-testid="option-key" aria-hidden className="max-md:hidden">{i + 1}</Kbd>}</button>
          ))}
        </div>
      )}
      {typedLabels.length > 0 && (
        <ul aria-label="Added labels" className="flex flex-wrap gap-2">
          {typedLabels.map((l) => (
            <li key={l}>
              <button type="button" aria-label={`Remove label ${l}`} onClick={() => toggle(l)} className={chip(true)}>{l}<XIcon className="size-3" aria-hidden /></button>
            </li>
          ))}
        </ul>
      )}
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); add(open && options[current] ? options[current].name : text) }}>
        <Input
          aria-label="Add a label" placeholder="Add a label" value={text} autoComplete="off"
          role="combobox" aria-expanded={open} aria-controls={open ? listId : undefined} aria-autocomplete="list"
          aria-activedescendant={open ? `${listId}-${current}` : undefined}
          aria-invalid={problem ? true : undefined}
          onChange={(e) => { setText(e.target.value); setActive(0); setProblem(null) }}
          onFocus={() => setFocused(true)} onBlur={() => setFocused(false)} onKeyDown={onKeyDown}
          className="h-11 md:h-9"
        />
        <Button type="submit" variant="outline" className="h-11 md:h-9"><PlusIcon aria-hidden />Add</Button>
      </form>
      {open && (
        <ul id={listId} role="listbox" aria-label="Labels of the repo" data-testid="label-options" className="max-h-56 overflow-y-auto rounded-lg border bg-card p-1">
          {options.map((o, i) => (
            <li
              key={o.name} id={`${listId}-${i}`} role="option" aria-selected={i === current} data-testid="label-option" data-new={o.isNew || undefined}
              onMouseDown={(e) => e.preventDefault()} // keep the focus in the box
              onClick={() => add(o.name)} onMouseEnter={() => setActive(i)}
              className={cn('flex min-h-11 cursor-pointer items-center gap-2 rounded-md px-2 text-sm md:min-h-8', i === current && 'bg-muted')}
            >
              <span aria-hidden className="size-3 shrink-0 rounded-full ring-1 ring-inset ring-border" style={{ backgroundColor: dotColor(o.color) }} />
              <span className="min-w-0 flex-1 truncate">{o.isNew ? `Add "${o.name}"` : o.name}</span>
              {o.isNew && <span className="shrink-0 rounded-full bg-primary/10 px-2 py-0.5 text-xs font-medium text-primary">new label</span>}
            </li>
          ))}
        </ul>
      )}
      {problem && <p role="status" className="text-sm text-destructive">{problem}</p>}
    </div>
  )
}
