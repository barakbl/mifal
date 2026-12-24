import { CpuIcon } from 'lucide-react'
import { useState } from 'react'
import type { CoderTip } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { useIssueModel } from './hooks'
import { ModelEffortSheet } from './ModelEffortSheet'
import { settingText } from './lib'

/** The run page's chip ("Opus · high"): the model and effort the next Coder step uses. Tapping it opens the sheet. */
export function ModelChip({ number, tip = null, className }: { number: number; tip?: CoderTip | null; className?: string }) {
  const q = useIssueModel(number)
  const [open, setOpen] = useState(false)
  if (!q.data) return null
  const text = settingText(q.data.effective_model, q.data.effective_effort)
  const own = q.data.model != null || q.data.effort != null
  return (
    <>
      <button
        type="button"
        data-testid="model-chip"
        aria-label={`Coder: ${text}${own ? '' : ' (default)'}. Change`}
        onClick={() => setOpen(true)}
        className={cn(
          'inline-flex min-h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border bg-card px-2.5 py-1 text-xs font-medium outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring/50 max-md:min-h-11',
          className,
        )}
      >
        <CpuIcon className="size-3.5 text-muted-foreground" aria-hidden />
        <span>Coder: {text}</span>
        {!own && <span className="font-normal text-muted-foreground" data-testid="model-chip-default">default</span>}
      </button>
      <ModelEffortSheet number={number} open={open} onOpenChange={setOpen} tip={tip} />
    </>
  )
}

/** A card's small chip: only when the ticket is not on Default for the model or the effort ("Opus · high", "Opus", "high"). */
export function CardModelChip({ model, effort, className }: { model?: string | null; effort?: string | null; className?: string }) {
  if (!model && !effort) return null
  const text = settingText(model, effort)
  return (
    <span
      data-testid="card-model-chip"
      aria-label={`Coder: ${text}`}
      className={cn('inline-flex items-center gap-1 rounded-full border bg-card px-1.5 py-0.5 text-[11px] font-medium text-muted-foreground', className)}
    >
      <CpuIcon className="size-3" aria-hidden />
      {text}
    </span>
  )
}
