import { CheckIcon, ChevronDownIcon, ChevronUpIcon } from 'lucide-react'
import { useId, useState, type ReactNode } from 'react'
import { cn } from '@/lib/utils'
import { usePrint } from './print'

export type StepKind = 'done' | 'current' | 'next'

const WORD: Record<StepKind, string> = { done: 'Done', current: 'Now', next: 'Later' }

/** The marker on the rail: a filled check (done), a primary ring with a dot (current) or a dashed circle (later) (R77). */
function Marker({ kind }: { kind: StepKind }) {
  return (
    <span
      aria-hidden
      data-marker={kind}
      className={cn(
        'absolute top-1 left-0 grid size-4 place-items-center rounded-full bg-background',
        kind === 'done' && 'bg-foreground text-background',
        kind === 'current' && 'border-2 border-primary',
        kind === 'next' && 'border border-dashed border-muted-foreground/70',
      )}
    >
      {kind === 'done' ? <CheckIcon className="size-3" strokeWidth={3} /> : null}
      {kind === 'current' ? <span className="size-1.5 rounded-full bg-primary" /> : null}
    </span>
  )
}

/** The steps of an experiment, or of the wizard, on one vertical rail. */
export function Timeline({ children, testId = 'lab-timeline' }: { children: ReactNode; testId?: string }) {
  return <ol data-testid={testId} className="mt-6 list-none p-0">{children}</ol>
}

/** One row of the rail: the marker, the line down to the next row and the content. The experiment's steps and the wizard's share it. */
export function StepShell({ id, kind, children }: { id: string; kind: StepKind; children: ReactNode }) {
  return (
    <li data-step={id} data-kind={kind} className="group relative pb-7 pl-9 last:pb-0">
      <Marker kind={kind} />
      <span aria-hidden className={cn('absolute top-6 bottom-0 left-[7.5px] w-px group-last:hidden', kind === 'done' ? 'bg-foreground' : 'bg-border')} />
      {children}
    </li>
  )
}

/**
 * One step. A done or current step folds and unfolds from its header (a button with the chevron, R82); a later step is muted, has no
 * button and shows its summary and its content at once. The summary shows while a step is folded. The state of the fold is kept per
 * `kind`, so a step that becomes the current one opens again.
 */
export function Step({ id, title, kind, date, summary, defaultOpen = false, children }: {
  id: string
  title: string
  kind: StepKind
  date?: string
  summary?: ReactNode
  defaultOpen?: boolean
  children?: ReactNode
}) {
  return <StepBody key={kind} id={id} title={title} kind={kind} date={date} summary={summary} defaultOpen={defaultOpen}>{children}</StepBody>
}

function StepBody({ id, title, kind, date, summary, defaultOpen, children }: {
  id: string; title: string; kind: StepKind; date?: string; summary?: ReactNode; defaultOpen: boolean; children?: ReactNode
}) {
  const print = usePrint()
  const [open, setOpen] = useState(defaultOpen)
  const panel = useId()
  const folds = kind !== 'next' && !print
  const showBody = folds ? open : true
  return (
    <StepShell id={id} kind={kind}>
      <h3 className={cn('text-base leading-6 font-semibold', kind === 'next' && 'text-muted-foreground', print && 'flex items-baseline gap-3')}>
        {print ? (
          <>
            <span><span className="sr-only">{WORD[kind]}: </span>{title}</span>
            {date ? <span className="ml-auto text-sm font-normal text-muted-foreground tabular-nums">{date}</span> : null}
          </>
        ) : folds ? (
          <button
            type="button"
            aria-expanded={open}
            aria-controls={panel}
            onClick={() => setOpen((o) => !o)}
            className="-my-1 flex min-h-8 w-full items-center gap-3 rounded-md py-1 text-left outline-none focus-visible:ring-3 focus-visible:ring-ring/50 pointer-coarse:min-h-11"
          >
            <span><span className="sr-only">{WORD[kind]}: </span>{title}</span>
            {date ? <span className="ml-auto text-sm font-normal text-muted-foreground tabular-nums">{date}</span> : null}
            {open ? <ChevronUpIcon aria-hidden className={cn('size-4 shrink-0', date ? '' : 'ml-auto')} /> : <ChevronDownIcon aria-hidden className={cn('size-4 shrink-0', date ? '' : 'ml-auto')} />}
          </button>
        ) : (
          <><span className="sr-only">{WORD[kind]}: </span>{title}</>
        )}
      </h3>
      {summary && (kind === 'next' || (!print && !open)) ? <p data-testid={`lab-summary-${id}`} className="text-base text-muted-foreground">{summary}</p> : null}
      {children ? <div id={panel} hidden={!showBody} className={cn(showBody && 'mt-3')}>{children}</div> : null}
    </StepShell>
  )
}
