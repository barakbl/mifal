import { useEffect, useState } from 'react'
import { CircleAlertIcon, GitMergeIcon, LoaderCircleIcon, PlusIcon, TriangleAlertIcon, XIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import type { BoardCard, MergeMethod, MergeOutcomeKind, MergeRule, MergeRules, MergeRunResult, RiskLevel } from '@/lib/api/types'
import { useNow } from '@/lib/format-run'
import { cn } from '@/lib/utils'
import { inTurn, lineCards, stepText, waitingText } from './mergeLine'
import { PendingSpinner } from './PendingSpinner'
import { RequiredChecks } from './RequiredChecks'
import { MERGE_OUTCOME, MERGE_TONE, mergeBadge, canSendBackFromMerge, mergeCandidates, useMergeCheckNames, useMergeRules, useRunMerge, useSaveMergeRules } from './merge'

const MIN_WAIT = 5
const MAX_WAIT = 240
const MAX_BUDGET = 3600
const validRerun = (v: string) => /^[0-3]$/.test(v)
const validBudget = (v: string) => /^\d+$/.test(v) && Number(v) >= 1 && Number(v) <= MAX_BUDGET
const validWait = (v: string) => /^\d+$/.test(v) && Number(v) >= MIN_WAIT && Number(v) <= MAX_WAIT

const LEVELS: { id: RiskLevel; label: string }[] = [
  { id: 'low', label: 'Low risk' },
  { id: 'medium', label: 'Medium risk' },
  { id: 'high', label: 'High risk' },
]
const RULES: { id: MergeRule; label: string }[] = [
  { id: 'auto', label: 'Auto-merge' },
  { id: 'review', label: 'Needs review' },
]
const ON_OFF: { id: 'on' | 'off'; label: string }[] = [
  { id: 'on', label: 'On' },
  { id: 'off', label: 'Off' },
]
const METHODS: { id: MergeMethod; label: string }[] = [
  { id: 'squash', label: 'Squash' },
  { id: 'merge', label: 'Merge' },
  { id: 'rebase', label: 'Rebase' },
]

/** A small segmented control: one button per option, exactly one pressed. */
function Segmented<T extends string>({
  label, value, options, onChange, testId, describedBy,
}: { label: string; value: T; options: { id: T; label: string }[]; onChange: (v: T) => void; testId: string; describedBy?: string }) {
  return (
    <div role="group" aria-label={label} aria-describedby={describedBy} data-testid={testId} className="inline-flex rounded-lg bg-muted p-0.5 max-sm:w-full">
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

/** A GitHub login, as the server accepts it (a bot's ends in "[bot]"). */
const LOGIN = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})(?:\[bot\])?$/

/** The GitHub accounts whose issues may auto-merge: removable chips plus an input to add one. */
function AuthorList({ authors, onChange }: { authors: string[]; onChange: (authors: string[]) => void }) {
  const [text, setText] = useState('')
  const [error, setError] = useState<string | null>(null)
  const add = () => {
    const login = text.trim().replace(/^@/, '')
    if (!login) return
    if (!LOGIN.test(login)) {
      setError('Enter a GitHub username, such as octocat (not an email).')
      return
    }
    if (!authors.some((a) => a.toLowerCase() === login.toLowerCase())) onChange([...authors, login])
    setText('')
    setError(null)
  }
  return (
    <div className="flex flex-col gap-2" data-testid="auto-authors">
      <label htmlFor="auto-author-input" className="text-sm">Auto-merge only issues opened by</label>
      {authors.length > 0 ? (
        <ul aria-label="Auto-merge authors" className="flex flex-wrap gap-1.5">
          {authors.map((a) => (
            <li key={a} data-testid={`auto-author-${a}`} className="inline-flex items-center gap-1 rounded-full bg-muted py-0.5 pr-0.5 pl-2.5 text-xs font-medium">
              @{a}
              <button
                type="button"
                aria-label={`Remove @${a}`}
                data-testid={`auto-author-remove-${a}`}
                onClick={() => onChange(authors.filter((x) => x !== a))}
                className="inline-flex size-5 items-center justify-center rounded-full text-muted-foreground outline-none hover:bg-background hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring max-md:size-8"
              >
                <XIcon className="size-3" aria-hidden />
              </button>
            </li>
          ))}
        </ul>
      ) : (
        <p data-testid="auto-authors-empty" className="flex items-start gap-2 rounded-md bg-status-warn/8 px-2.5 py-1.5 text-xs">
          <TriangleAlertIcon className="mt-px size-3.5 shrink-0 text-status-warn-text" aria-hidden />
          No one yet, so nothing auto-merges: every task waits for a review mark.
        </p>
      )}
      <div className="flex gap-2">
        <Input
          id="auto-author-input"
          data-testid="auto-author-input"
          placeholder="GitHub username"
          autoComplete="off"
          spellCheck={false}
          value={text}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? 'auto-author-error' : undefined}
          onChange={(e) => { setText(e.target.value); setError(null) }}
          onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); add() } }}
          className="h-8 flex-1 max-md:h-11"
        />
        <Button type="button" variant="outline" size="sm" className="h-8 max-md:h-11" data-testid="auto-author-add" disabled={!text.trim()} onClick={add}>
          <PlusIcon aria-hidden /> Add
        </Button>
      </div>
      {error && <p id="auto-author-error" role="alert" className="text-xs text-status-fail-text">{error}</p>}
    </div>
  )
}

const CANT_MERGE: MergeOutcomeKind[] = ['checks', 'blocked', 'behind', 'draft', 'conflict', 'needs_review', 'unknown', 'error', 'sha_mismatch', 'merge_failed', 'base_red']

/** The merge queue as the board sees it: the line in order, then the PRs that can't merge yet and why. */
function QueueList({ cards, onSendBack, ciMerge = false }: { cards: BoardCard[]; onSendBack?: (n: number) => void; ciMerge?: boolean }) {
  const now = useNow(true, 30_000)
  const line = lineCards(cards)
  const stuck = cards.filter((c) => c.merge_line_pos == null && c.merge_state && CANT_MERGE.includes(c.merge_state) && c.state !== 'closed')
  if (line.length === 0 && stuck.length === 0) return null
  return (
    <div data-testid="merge-queue-list-dialog" className="flex flex-col gap-3">
      {line.length > 0 && (
        <section aria-label="Merge queue" className="flex flex-col gap-1">
          <h3 className="text-xs font-semibold">Merge queue</h3>
          <ol className="flex flex-col divide-y rounded-lg border">
            {line.map((c) => (
              <li key={c.number} data-testid={`queue-item-${c.number}`} className="flex flex-wrap items-center gap-x-2 gap-y-0.5 p-2 text-xs">
                <span className="font-mono font-medium text-muted-foreground">{c.merge_line_pos}.</span>
                <span className="font-mono font-medium">#{c.number}</span>
                <span className="min-w-0 flex-1 truncate">{c.title}</span>
                <span className="text-muted-foreground tabular-nums">
                  {inTurn(c) ? stepText(c, undefined, now, ciMerge) : (waitingText(c, undefined, now, undefined, ciMerge) ?? 'Queued')}
                </span>
              </li>
            ))}
          </ol>
        </section>
      )}
      {stuck.length > 0 && (
        <section aria-label="Can't merge yet" className="flex flex-col gap-1">
          <h3 className="text-xs font-semibold">Can't merge yet</h3>
          <ul className="flex flex-col divide-y rounded-lg border">
            {stuck.map((c) => (
              <li key={c.number} data-testid={`cant-merge-${c.number}`} className="flex flex-col gap-0.5 p-2 text-xs">
                <span className="flex items-center gap-2">
                  <span className="font-mono font-medium">#{c.number}</span>
                  <span className="min-w-0 flex-1 truncate">{c.title}</span>
                  <span className="text-muted-foreground">{MERGE_OUTCOME[c.merge_state as MergeOutcomeKind].label}</span>
                  {onSendBack && canSendBackFromMerge(c) && (
                    <Button
                      variant="outline" size="sm" className="max-md:h-11" data-testid={`cant-merge-send-back-${c.number}`}
                      aria-label={`Send #${c.number} back to the Coder`} onClick={() => onSendBack(c.number)}
                    >
                      Send back
                    </Button>
                  )}
                </span>
                {(c.merge_summary ?? c.merge_detail) && <span className="line-clamp-2 break-words text-muted-foreground">{c.merge_summary ?? c.merge_detail}</span>}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}

function Outcomes({ result, titles, cardsByNumber }: { result: MergeRunResult; titles: Map<number, string>; cardsByNumber: Map<number, BoardCard> }) {
  if (result.outcomes.length === 0) {
    return <p data-testid="merge-empty" className="rounded-lg border border-dashed p-3 text-sm text-muted-foreground">No finished tasks with a pull request on this board.</p>
  }
  return (
    <ul data-testid="merge-outcomes" aria-label="Merge results" className="flex flex-col divide-y rounded-lg border">
      {result.outcomes.map((o) => {
        const card = cardsByNumber.get(o.number)
        // a merging outcome reads like the card: In progress for the turn holder, Queued · #k for one waiting
        const meta = o.outcome === 'merging' && card ? mergeBadge({ ...card, merge_state: 'merging' }) : { ...MERGE_OUTCOME[o.outcome], busy: o.outcome === 'pending' || o.outcome === 'resolving' || o.outcome === 'merging' }
        return (
          <li key={o.number} data-testid={`merge-outcome-${o.number}`} data-outcome={o.outcome} className="flex flex-col gap-1 p-3 text-sm">
            <span className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-xs font-medium">#{o.number}</span>
              {titles.get(o.number) && <span className="min-w-0 truncate text-xs font-medium">{titles.get(o.number)}</span>}
              <span className="text-xs text-muted-foreground">PR #{o.pr}</span>
              <span className={cn('ml-auto inline-flex items-center gap-1 rounded-full px-1.5 py-px text-[11px] font-medium ring-1 ring-inset', MERGE_TONE[meta.tone])}>
                {meta.busy && <PendingSpinner />}
                {meta.label}
              </span>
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
  open, onOpenChange, workflow, cards, onSendBack, ciMerge = false,
}: { open: boolean; onOpenChange: (open: boolean) => void; workflow: string; cards?: BoardCard[]; onSendBack?: (n: number) => void; ciMerge?: boolean }) {
  const rules = useMergeRules(workflow, open)
  const checkNames = useMergeCheckNames(workflow, open)
  const save = useSaveMergeRules(workflow)
  const run = useRunMerge(workflow)
  const [draft, setDraft] = useState<MergeRules | null>(null)
  const [result, setResult] = useState<MergeRunResult | null>(null)
  const [rerunText, setRerunText] = useState<string | null>(null)  // the rerun-limit field while it is typed
  const [budgetText, setBudgetText] = useState<string | null>(null)  // the budget field while it is typed
  const [waitText, setWaitText] = useState<string | null>(null)  // the field while it is typed (may be out of range)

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
  const maxWait = current?.checks_max_wait_min ?? 60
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
      const res = await run.mutateAsync(undefined)
      setResult(res)
      const started = res.outcomes.filter((o) => o.outcome === 'merging').length
      if (started > 0) toast.success(`${started} merge${started === 1 ? '' : 's'} started`, { description: 'Follow them on the cards: each shows In progress, then Merged or Merge failed.' })
    } catch (e) {
      toast.error('The merge manager could not run', { description: e instanceof Error ? e.message : undefined })
    }
  }

  const titles = new Map((cards ?? []).map((c) => [c.number, c.title]))
  const cardsByNumber = new Map((cards ?? []).map((c) => [c.number, c]))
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
            Starts a merge stage for each finished task's pull request that passes the rules. A pull request is merged on GitHub only after its checks pass; if a conflict can't be resolved or tests fail that the Coder can't fix, the stage fails and you resolve it by hand.
          </DialogDescription>
        </DialogHeader>

        {rules.isPending && !current && (
          <div data-testid="merge-rules-loading" role="status" className="flex flex-col gap-3" aria-label="Loading the merge rules">
            <span className="text-sm text-muted-foreground">Loading rules…</span>
            {LEVELS.map((l) => <div key={l.id} className="h-8 animate-pulse rounded-lg bg-muted max-md:h-11" />)}
          </div>
        )}
        {rules.isError && (
          <div role="alert" className="flex items-center gap-2 rounded-md bg-status-fail/8 px-3 py-2 text-sm text-status-fail-text">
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
            <AuthorList authors={current.auto_authors ?? []} onChange={(auto_authors) => change({ auto_authors })} />
            <p className="text-xs text-muted-foreground">“Auto-merge” applies only to these people's issues. Anyone else's task needs a review mark, whatever its risk.</p>
            <div className="flex flex-wrap items-center justify-between gap-2 max-sm:flex-col max-sm:items-stretch">
              <span className="text-sm">Merge method</span>
              <Segmented label="Merge method" testId="rule-method" value={current.method} options={METHODS} onChange={(v) => change({ method: v })} />
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 max-sm:flex-col max-sm:items-stretch">
              <span className="text-sm">Fix red CI automatically</span>
              <Segmented
                label="Fix red CI automatically"
                testId="rule-ci-recovery"
                value={current.auto_ci_recovery === false ? 'off' : 'on'}
                options={ON_OFF}
                onChange={(v) => change({ auto_ci_recovery: v === 'on' })}
              />
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 max-sm:flex-col max-sm:items-stretch">
              <span className="text-sm">Merge only a branch that contains the current base</span>
              <Segmented
                label="Merge only a branch that contains the current base"
                testId="rule-up-to-date"
                describedBy="rule-up-to-date-hint"
                value={current.require_up_to_date === false ? 'off' : 'on'}
                options={ON_OFF}
                onChange={(v) => change({ require_up_to_date: v === 'on' })}
              />
            </div>
            <p id="rule-up-to-date-hint" className="text-xs text-muted-foreground">
              On: a branch that is behind is rebased and tested again before it merges, even when GitHub says it is clean. Off: a branch that is behind merges as GitHub reports it, with no rebase or retest.
            </p>
            <div className="flex flex-wrap items-center justify-between gap-2 max-sm:flex-col max-sm:items-stretch">
              <label htmlFor="rule-max-wait" className="text-sm">Longest wait for checks (minutes)</label>
              <Input
                id="rule-max-wait"
                data-testid="rule-max-wait"
                type="number"
                inputMode="numeric"
                min={MIN_WAIT}
                max={MAX_WAIT}
                value={waitText ?? String(maxWait)}
                aria-invalid={waitText !== null && !validWait(waitText) ? true : undefined}
                aria-describedby={waitText !== null && !validWait(waitText) ? 'rule-max-wait-hint' : undefined}
                onChange={(e) => {
                  setWaitText(e.target.value)
                  if (validWait(e.target.value)) change({ checks_max_wait_min: Number(e.target.value) })
                }}
                onBlur={() => setWaitText(null)}
                className="h-8 w-24 max-sm:h-11 max-sm:w-full"
              />
            </div>
            {waitText !== null && !validWait(waitText) && (
              <p id="rule-max-wait-hint" role="alert" className="text-xs text-status-fail-text">Enter {MIN_WAIT} to {MAX_WAIT}.</p>
            )}
            <div className="flex flex-wrap items-center justify-between gap-2 max-sm:flex-col max-sm:items-stretch">
              <label htmlFor="rule-base-rerun-limit" className="text-sm">Reruns of a red main’s failed jobs (0 to 3)</label>
              <Input
                id="rule-base-rerun-limit"
                data-testid="rule-base-rerun-limit"
                type="number"
                inputMode="numeric"
                min={0}
                max={3}
                value={rerunText ?? String(current?.base_rerun_limit ?? 2)}
                aria-invalid={rerunText !== null && !validRerun(rerunText) ? true : undefined}
                aria-describedby={rerunText !== null && !validRerun(rerunText) ? 'rule-base-rerun-limit-hint' : undefined}
                onChange={(e) => {
                  setRerunText(e.target.value)
                  if (validRerun(e.target.value)) change({ base_rerun_limit: Number(e.target.value) })
                }}
                onBlur={() => setRerunText(null)}
                className="h-8 w-24 max-sm:h-11 max-sm:w-full"
              />
            </div>
            {rerunText !== null && !validRerun(rerunText) && (
              <p id="rule-base-rerun-limit-hint" role="alert" className="text-xs text-status-fail-text">Enter 0 to 3.</p>
            )}
            <div className="flex flex-wrap items-center justify-between gap-2 max-sm:flex-col max-sm:items-stretch">
              <label htmlFor="rule-test-budget" className="text-sm">Test time a PR may add (seconds)</label>
              <Input
                id="rule-test-budget"
                data-testid="rule-test-budget"
                type="number"
                inputMode="numeric"
                min={1}
                max={MAX_BUDGET}
                value={budgetText ?? String(current?.test_time_budget_s ?? 20)}
                aria-invalid={budgetText !== null && !validBudget(budgetText) ? true : undefined}
                aria-describedby={budgetText !== null && !validBudget(budgetText) ? 'rule-test-budget-hint' : undefined}
                onChange={(e) => {
                  setBudgetText(e.target.value)
                  if (validBudget(e.target.value)) change({ test_time_budget_s: Number(e.target.value) })
                }}
                onBlur={() => setBudgetText(null)}
                className="h-8 w-24 max-sm:h-11 max-sm:w-full"
              />
            </div>
            {budgetText !== null && !validBudget(budgetText) && (
              <p id="rule-test-budget-hint" role="alert" className="text-xs text-status-fail-text">Enter 1 to {MAX_BUDGET}.</p>
            )}
            <p className="text-xs text-muted-foreground" data-testid="test-budget-note">
              A PR that adds more than this to the suite's test time, or a new test over 5 s, gets one comment per commit and “Adds N s of tests” on its card. A warning only: the merge is never blocked.
            </p>
            <p className="text-xs text-muted-foreground" data-testid="ci-recovery-note">
              On: when the required checks fail and no test failed, the failed jobs run once more; when a test the PR touches fails even after its retry, the Coder gets one try per commit. Off: the stage just fails.
            </p>
            <RequiredChecks
              checks={current.required_checks ?? ['test']}
              suggestions={checkNames.data?.names ?? []}
              suggestionsState={checkNames.isPending ? 'loading' : checkNames.isError ? 'error' : 'ready'}
              onChange={(required_checks) => change({ required_checks })}
            />
            <p className="text-xs text-muted-foreground" data-testid="merge-stage-note">
              Merges go through a queue, one PR at a time: the first in line has its turn and each card shows its step, its place in line and an estimate. In its turn a PR rebases a conflicting branch, runs only the tests of the changed files, then waits for the required GitHub checks before merging: as long as one is still running, up to {maxWait} minutes, then it shows Waiting for CI and merges when they pass. Needs the server to stay running.
            </p>
          </section>
        )}

        <p className="text-xs text-muted-foreground" data-testid="merge-scope">
          {scope} Pull requests that pass the rules start merging, and a merge can't be undone.
        </p>

        <div role="status" aria-live="polite">
          {run.isPending && <span className="sr-only">Merging…</span>}
          {cards && <QueueList cards={cards} ciMerge={ciMerge} onSendBack={onSendBack ? (n) => { onOpenChange(false); onSendBack(n) } : undefined} />}
          {result && <Outcomes result={result} titles={titles} cardsByNumber={cardsByNumber} />}
        </div>

        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button variant="outline" className="max-md:h-11" data-testid="merge-save" disabled={!dirty || save.isPending} onClick={() => void saveRules()}>
            Save rules
          </Button>
          <Button className="max-md:h-11" data-testid="merge-run" disabled={!current || run.isPending || save.isPending} onClick={() => void runNow()}>
            {run.isPending ? <LoaderCircleIcon className="animate-spin" aria-label="Merging" /> : <GitMergeIcon aria-hidden />} Start merging
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  )
}
