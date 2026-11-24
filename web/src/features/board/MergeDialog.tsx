import { useEffect, useState } from 'react'
import { CircleAlertIcon, GitMergeIcon, LoaderCircleIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import type { BoardCard, MergeMethod, MergeRule, MergeRules, MergeRunResult, RiskLevel } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { MERGE_OUTCOME, MERGE_TONE, mergeCandidates, useMergeRules, useRunMerge, useSaveMergeRules } from './merge'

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
            'inline-flex h-8 flex-1 items-center justify-center rounded-md px-3 text-xs font-medium whitespace-nowrap outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring max-md:h-11',
            value === o.id ? 'bg-background text-foreground shadow-sm ring-1 ring-border' : 'text-muted-foreground hover:text-foreground',
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

function Outcomes({ result, titles }: { result: MergeRunResult; titles: Map<number, string> }) {
  if (result.outcomes.length === 0) {
    return <p data-testid="merge-empty" className="rounded-lg border border-dashed p-3 text-sm text-muted-foreground">No finished tasks with a pull request on this board.</p>
  }
  return (
    <ul data-testid="merge-outcomes" aria-label="Merge results" className="flex flex-col divide-y rounded-lg border">
      {result.outcomes.map((o) => {
        const meta = MERGE_OUTCOME[o.outcome]
        return (
          <li key={o.number} data-testid={`merge-outcome-${o.number}`} data-outcome={o.outcome} className="flex flex-col gap-1 p-3 text-sm">
            <span className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-xs font-medium">#{o.number}</span>
              {titles.get(o.number) && <span className="min-w-0 truncate text-xs font-medium">{titles.get(o.number)}</span>}
              <span className="text-xs text-muted-foreground">PR #{o.pr}</span>
              <span className={cn('ml-auto rounded-full px-1.5 py-px text-[11px] font-medium ring-1 ring-inset', MERGE_TONE[meta.tone])}>{meta.label}</span>
            </span>
            {o.detail && <span className="text-xs break-words text-muted-foreground">{o.detail}</span>}
          </li>
        )
      })}
    </ul>
  )
}

/** Per-board merge rules (what each risk level does) and the "Merge pull requests now" action with its outcomes. */
export function MergeDialog({
  open, onOpenChange, workflow, cards,
}: { open: boolean; onOpenChange: (open: boolean) => void; workflow: string; cards?: BoardCard[] }) {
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
    // unsaved rule changes would be ignored by the server: save them first
    if (draft) {
      try {
        await save.mutateAsync(draft)
      } catch (e) {
        toast.error('Could not save the merge rules', { description: e instanceof Error ? e.message : 'Nothing was merged.' })
        return
      }
      setDraft(null)
    }
    try {
      setResult(await run.mutateAsync(undefined))
    } catch (e) {
      toast.error('The merge manager could not run', { description: e instanceof Error ? e.message : undefined })
    }
  }

  const titles = new Map((cards ?? []).map((c) => [c.number, c.title]))
  const candidates = cards ? mergeCandidates(cards).length : null
  const scope = candidates === null
    ? 'It runs on every finished task with an open pull request on this board.'
    : candidates === 1
      ? 'It runs on the 1 finished task with an open pull request on this board.'
      : `It runs on the ${candidates} finished tasks with an open pull request on this board.`

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[90dvh] flex-col gap-4 overflow-y-auto sm:max-w-lg" data-testid="merge-dialog">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2"><GitMergeIcon className="size-4" aria-hidden /> Merge manager</DialogTitle>
          <DialogDescription>
            Checks each finished task's pull request for conflicts and merges it on GitHub. Pull requests with conflicts or failing checks are never merged.
          </DialogDescription>
        </DialogHeader>

        {rules.isPending && !current && (
          <div data-testid="merge-rules-loading" role="status" className="flex flex-col gap-3" aria-label="Loading the merge rules">
            <span className="text-sm text-muted-foreground">Loading rules…</span>
            {LEVELS.map((l) => <div key={l.id} className="h-8 animate-pulse rounded-lg bg-muted max-md:h-11" />)}
          </div>
        )}
        {rules.isError && (
          <div role="alert" className="flex items-center gap-2 rounded-md bg-status-fail/8 px-3 py-2 text-sm text-status-fail">
            <CircleAlertIcon className="size-4 shrink-0" aria-hidden />
            <span className="flex-1">Could not load the rules, so the merge manager can't run yet.</span>
            <Button variant="outline" size="sm" className="max-md:h-11" data-testid="merge-rules-retry" onClick={() => void rules.refetch()}>
              Retry
            </Button>
          </div>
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

        <p className="text-xs text-muted-foreground" data-testid="merge-scope">
          {scope} Pull requests that pass the rules are merged on GitHub right away, and a merge can't be undone.
        </p>

        <div role="status" aria-live="polite">
          {run.isPending && <span className="sr-only">Merging…</span>}
          {result && <Outcomes result={result} titles={titles} />}
        </div>

        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button variant="outline" className="max-md:h-11" data-testid="merge-save" disabled={!dirty || save.isPending} onClick={() => void saveRules()}>
            Save rules
          </Button>
          <Button className="max-md:h-11" data-testid="merge-run" disabled={!current || run.isPending || save.isPending} onClick={() => void runNow()}>
            {run.isPending ? <LoaderCircleIcon className="animate-spin" aria-label="Merging" /> : <GitMergeIcon aria-hidden />} Merge pull requests now
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  )
}
