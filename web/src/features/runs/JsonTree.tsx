import { useState } from 'react'
import { ChevronRightIcon } from 'lucide-react'
import { cn } from '@/lib/utils'
import { CopyButton } from './common'

type Json = string | number | boolean | null | Json[] | { [k: string]: Json }

const LONG = 140

function Scalar({ value }: { value: string | number | boolean | null }) {
  if (value === null) return <span className="text-muted-foreground italic">null</span>
  if (typeof value === 'number') return <span className="text-status-active-text">{value}</span>
  if (typeof value === 'boolean') return <span className="text-node-check">{String(value)}</span>
  if (value.length > LONG || value.includes('\n')) {
    return (
      <pre tabIndex={0} className="mt-1 max-h-56 overflow-auto rounded-md bg-muted/70 px-2.5 py-1.5 font-mono text-[11.5px] leading-relaxed whitespace-pre text-foreground/90 ring-1 ring-foreground/5 outline-none focus-visible:ring-ring/50">
        {value}
      </pre>
    )
  }
  return <span className="font-mono break-all text-status-ok-text">“{value}”</span>
}

function Node({ name, value, depth, open0 }: { name: string | null; value: Json; depth: number; open0: number }) {
  const isArr = Array.isArray(value)
  const container = value !== null && typeof value === 'object'
  const [open, setOpen] = useState(depth < open0)
  const label = name != null && <span className="font-mono text-foreground/70">{name}<span className="text-muted-foreground/60">: </span></span>

  if (!container) {
    const multi = typeof value === 'string' && (value.length > LONG || value.includes('\n'))
    return (
      <div className={cn('py-px pl-4', multi && 'pb-1')}>
        {label}
        <Scalar value={value} />
      </div>
    )
  }
  const entries = isArr ? value.map((v, i) => [String(i), v] as const) : Object.entries(value)
  const summary = isArr ? `[${entries.length}]` : `{${entries.length}}`
  return (
    <div>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="flex items-center gap-0.5 rounded py-px text-left outline-none hover:bg-muted/60 focus-visible:ring-2 focus-visible:ring-ring/50"
      >
        <ChevronRightIcon className={cn('size-3.5 shrink-0 text-muted-foreground transition-transform motion-reduce:transition-none', open && 'rotate-90')} />
        {label}
        <span className="text-muted-foreground">{summary}</span>
      </button>
      {open && entries.length > 0 && (
        <div className="ml-[7px] border-l border-border pl-2">
          {entries.map(([k, v]) => <Node key={k} name={k} value={v as Json} depth={depth + 1} open0={open0} />)}
        </div>
      )}
    </div>
  )
}

/** Small collapsible JSON tree. Strings in mono; long strings scroll inside a pre. */
export function JsonTree({ value, defaultDepth = 2, className }: { value: unknown; defaultDepth?: number; className?: string }) {
  return (
    <div data-testid="json-tree" className={cn('relative rounded-lg border bg-card px-2.5 py-2 text-[12px] leading-relaxed', className)}>
      <CopyButton text={() => JSON.stringify(value, null, 2)} label="Copy JSON" className="absolute top-1 right-1" />
      <div className="pr-6">
        <Node name={null} value={value as Json} depth={0} open0={defaultDepth} />
      </div>
    </div>
  )
}
