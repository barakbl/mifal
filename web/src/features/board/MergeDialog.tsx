import { useEffect, useState } from 'react'
import { CircleAlertIcon, GitMergeIcon, LoaderCircleIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import type { MergeMethod, MergeRule, MergeRules, MergeRunResult, RiskLevel } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { MERGE_OUTCOME, useMergeRules, useRunMerge, useSaveMergeRules } from './merge'

const LEVELS: { id: RiskLevel; label: string }[] = [
  { id: 'low', label: 'Low risk' },
  { id: 'medium', label: 'Medium risk' },
  { id: 'high', label: 'High risk' },
]
const RULES: { id: MergeRule; label: string }[] = [
  { id: 'auto', label: 'Auto-merge' },
  { id: 'review', label: 'Needs review' },
]
const METHODS: { id: MergeMethod; label: string }[] = [
  { id: 'squash', label: 'Squash' },
  { id: 'merge', label: 'Merge' },
  { id: 'rebase', label: 'Rebase' },
]

const TONE = {
  ok: 'bg-status-ok/12 text-status-ok ring-status-ok/25',
  warn: 'bg-status-warn/12 text-status-warn ring-status-warn/25',
  fail: 'bg-status-fail/8 text-status-fail ring-status-fail/25',
  muted: 'bg-muted text-muted-foreground ring-border',
} as const

/** A small segmented control: one button per option, exactly one pressed. */
function Segmented<T extends string>({
  label, value, options, onChange, testId,
}: { label: string; value: T; options: { id: T; label: string }[]; onChange: (v: T) => void; testId: string }) {
  return (
    <div role="group" aria-label={label} data-testid={testId} className="inline-flex rounded-lg bg-muted p-0.5 max-sm:w-full">
      {options.map((o) => (
        <button
          key={o.id}
          type="button"
          aria-pressed={value === o.id}
          data-testid={`${testId}-${o.id}`}
          onClick={() => onChange(o.id)}
          className={cn(
            'inline-flex h-8 flex-1 items-center justify-center rounded-md px-3 text-xs font-medium whitespace-nowrap outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring max-md:h-10',
            value === o.id ? 'bg-background text-foreground shadow-sm ring-1 ring-border' : 'text-muted-foreground hover:text-foreground',
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

function Outcomes({ result }: { result: MergeRunResult }) {
  if (result.outcomes.length === 0) {
    return <p data-testid="merge-empty" className="rounded-lg border border-dashed p-3 text-sm text-muted-foreground">No finished tasks with a pull request on this board.</p>
  }
  return (
    <ul data-testid="merge-outcomes" className="flex flex-col divide-y rounded-lg border">
      {result.outcomes.map((o) => {
        const meta = MERGE_OUTCOME[o.outcome]
        return (
          <li key={o.number} data-testid={`merge-outcome-${o.number}`} data-outcome={o.outcome} className="flex flex-col gap-1 p-3 text-sm">
            <span className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-xs font-medium">#{o.number}</span>
              <span className="text-xs text-muted-foreground">PR #{o.pr}</span>
              <span className={cn('ml-auto rounded-full px-1.5 py-px text-[11px] font-medium ring-1 ring-inset', TONE[meta.tone])}>{meta.label}</span>
            </span>
            {o.detail && <span className="text-xs break-words text-muted-foreground">{o.detail}</span>}
          </li>
        )
      })}
    </ul>
  )
}

/** Per-board merge rules (what each risk level does) and the "Run merge manager" action with its outcomes. */
export function MergeDialog({ open, onOpenChange, workflow }: { open: boolean; onOpenChange: (open: boolean) => void; workflow: string }) {
  const rules = useMergeRules(workflow, open)
  const save = useSaveMergeRules(workflow)
  const run = useRunMerge(workflow)
  const [draft, setDraft] = useState<MergeRules | null>(null)
  const [result, setResult] = useState<MergeRunResult | null>(null)

  useEffect(() => {
    if (open) {
      setDraft(null)
      setResult(null)
      run.reset()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])

  const current = draft ?? rules.data ?? null
  const dirty = draft !== null
  const change = (patch: Partial<MergeRules>) => current && setDraft({ ...current, ...patch })

  const saveRules = async () => {
    if (!draft) return
    try {
      await save.mutateAsync(draft)
      setDraft(null)
      toast.success('Merge rules saved')
    } catch (e) {
      toast.error('Could not save the merge rules', { description: e instanceof Error ? e.message : undefined })
    }
  }

  const runNow = async () => {
    try {
      // unsaved rule changes would be ignored by the server: save them first
      if (draft) await save.mutateAsync(draft)
      setDraft(null)
      setResult(await run.mutateAsync(undefined))
    } catch (e) {
      toast.error('The merge manager could not run', { description: e instanceof Error ? e.message : undefined })
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[90dvh] flex-col gap-4 overflow-y-auto sm:max-w-lg" data-testid="merge-dialog">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2"><GitMergeIcon className="size-4" aria-hidden /> Merge manager</DialogTitle>
          <DialogDescription>
            Checks each finished task's pull request for conflicts and merges it on GitHub. Pull requests with conflicts or failing checks are never merged.
          </DialogDescription>
        </DialogHeader>

        {rules.isError && (
          <p role="alert" className="flex items-center gap-2 rounded-md bg-status-fail/8 px-3 py-2 text-sm text-status-fail">
            <CircleAlertIcon className="size-4 shrink-0" aria-hidden /> Could not load the rules.
          </p>
        )}
        {current && (
          <section className="flex flex-col gap-3" aria-label="Merge rules">
            <h3 className="text-sm font-medium">Rules by risk level</h3>
            {LEVELS.map((l) => (
              <div key={l.id} className="flex flex-wrap items-center justify-between gap-2 max-sm:flex-col max-sm:items-stretch">
                <span className="text-sm">{l.label}</span>
                <Segmented
                  label={`${l.label} rule`}
                  testId={`rule-${l.id}`}
                  value={current.levels[l.id]}
                  options={RULES}
                  onChange={(v) => change({ levels: { ...current.levels, [l.id]: v } })}
                />
              </div>
            ))}
            <p className="text-xs text-muted-foreground">“Needs review” waits until someone marks the task reviewed. A task without a risk level counts as high.</p>
            <div className="flex flex-wrap items-center justify-between gap-2 max-sm:flex-col max-sm:items-stretch">
              <span className="text-sm">Merge method</span>
              <Segmented label="Merge method" testId="rule-method" value={current.method} options={METHODS} onChange={(v) => change({ method: v })} />
            </div>
          </section>
        )}

        {result && <Outcomes result={result} />}

        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button variant="outline" className="max-md:h-11" data-testid="merge-save" disabled={!dirty || save.isPending} onClick={() => void saveRules()}>
            Save rules
          </Button>
          <Button className="max-md:h-11" data-testid="merge-run" disabled={!current || run.isPending || save.isPending} onClick={() => void runNow()}>
            {run.isPending ? <LoaderCircleIcon className="animate-spin" /> : <GitMergeIcon />} Run now
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  )
}
