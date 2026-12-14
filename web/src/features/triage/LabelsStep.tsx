import { useState } from 'react'
import { PlusIcon, XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Kbd } from '@/components/ui/kbd'
import { cn } from '@/lib/utils'
import { validLabel } from './lib'

export function LabelsStep({ labels, suggested, onChange }: { labels: string[]; suggested: string[]; onChange: (l: string[]) => void }) {
  const [text, setText] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const toggle = (l: string) => onChange(labels.includes(l) ? labels.filter((x) => x !== l) : [...labels, l])
  const add = () => {
    const v = validLabel(text)
    if (!v.ok) return setProblem(v.reason)
    setProblem(null)
    setText('')
    if (!labels.includes(v.label)) onChange([...labels, v.label])
  }
  const typed = labels.filter((l) => !suggested.includes(l))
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
      {typed.length > 0 && (
        <ul aria-label="Added labels" className="flex flex-wrap gap-2">
          {typed.map((l) => (
            <li key={l}>
              <button type="button" aria-label={`Remove label ${l}`} onClick={() => toggle(l)} className={chip(true)}>{l}<XIcon className="size-3" aria-hidden /></button>
            </li>
          ))}
        </ul>
      )}
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); add() }}>
        <Input aria-label="Add a label" placeholder="Add a label" value={text} aria-invalid={problem ? true : undefined} onChange={(e) => { setText(e.target.value); setProblem(null) }} className="h-11 md:h-9" />
        <Button type="submit" variant="outline" className="h-11 md:h-9"><PlusIcon aria-hidden />Add</Button>
      </form>
      {problem && <p role="status" className="text-sm text-destructive">{problem}</p>}
    </div>
  )
}
