import { CrosshairIcon } from 'lucide-react'
import { Hint } from '@/components/hint'
import type { RoundNotes, WhereToLook as WhereToLookBlock } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { focusDiffFile } from './lib/diffFocus'

export const INSIDE_PLAN = 'The change stays inside the plan.'
export const NO_PLAN_FILES = 'The plan named no files, so changes cannot be checked against it.'

function Group({ title, hint, testId, children }: { title: string; hint?: string; testId: string; children: React.ReactNode }) {
  return (
    <div data-testid={testId} className="min-w-0 space-y-1">
      <h4 className="text-sm font-medium">
        {title}
        {hint && <span className="ml-1.5 text-xs font-normal text-muted-foreground">{hint}</span>}
      </h4>
      {children}
    </div>
  )
}

function Notes({ rounds, kind, many }: { rounds: RoundNotes[]; kind: 'deviations' | 'unsure'; many: boolean }) {
  return (
    <ul className="space-y-1 text-sm">
      {rounds.flatMap((r) => r[kind].map((item, i) => (
        <li key={`${r.round}-${i}`} className="flex min-w-0 gap-2">
          {many && <span className="shrink-0 rounded-full bg-muted px-1.5 text-[10.5px] leading-5 font-medium text-muted-foreground">Round {r.round}</span>}
          <span className="min-w-0 break-words">{item}{kind === 'deviations' && r.deviation_affects?.[item] ? <span className="text-muted-foreground"> (affects: {r.deviation_affects[item]})</span> : null}</span>
        </li>
      )))}
    </ul>
  )
}

/** The top of the run page (issue #249): what the change did outside the plan, shared files, removed tests and the
 *  Coder's own notes. Nothing for a run without the block (old records). */
export function WhereToLook({ block, onGotoStep }: { block: WhereToLookBlock | null | undefined; onGotoStep: (stepId: string) => void }) {
  if (!block) return null
  const open = (path: string) => {
    const step = block.file_steps?.[path] ?? block.diff_step
    if (!step) return
    focusDiffFile({ step, path })
    onGotoStep(step)
  }
  const file = (path: string, label?: React.ReactNode) => !(block.file_steps?.[path] ?? block.diff_step) ? (
    // no step holds this file's diff: plain text, not a button that does nothing
    <li key={path} className="min-w-0">
      <span data-testid="wtl-file-plain" className="inline-block max-w-full px-1 py-0.5 font-mono text-xs break-all max-md:py-2">{label ?? path}</span>
    </li>
  ) : (
    <li key={path} className="min-w-0">
      <Hint text={`Show ${path} in the diff`} focusable={false}><button
        type="button"
        onClick={() => open(path)}
        data-testid="wtl-file"
        className={cn('max-w-full rounded px-1 py-0.5 text-left font-mono text-xs break-all underline-offset-2 outline-none hover:bg-muted hover:underline focus-visible:ring-2 focus-visible:ring-ring/50 max-md:flex  max-md:w-full max-md:items-center')}
      >
        {label ?? path}
      </button></Hint>
    </li>
  )
  const withDev = block.rounds.filter((r) => r.deviations.length > 0)
  const withUnsure = block.rounds.filter((r) => r.unsure.length > 0)
  const stubs = block.rounds.flatMap((r) => r.stubs ?? [])
  const many = block.rounds.length > 1 || (block.rounds[0]?.round ?? 1) > 1
  const quiet = !block.outside_plan?.length && block.shared.length === 0 && block.tests_removed.length === 0 && block.rounds.length === 0
  return (
    <section data-testid="where-to-look" aria-label="Where to look" className="@container space-y-3 rounded-lg border bg-card p-3">
      <h3 className="flex items-center gap-1.5 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
        <CrosshairIcon className="size-3.5" aria-hidden /> Where to look
      </h3>
      {quiet && block.outside_plan != null ? (
        <p className="text-sm" data-testid="wtl-quiet">{INSIDE_PLAN}</p>
      ) : (
        <div className="space-y-3">
          {block.outside_plan == null && <p className="text-sm text-muted-foreground" data-testid="wtl-no-plan-files">{NO_PLAN_FILES}</p>}
          {block.outside_plan != null && block.outside_plan.length > 0 && (
            <Group title="Changed files the plan did not name" testId="wtl-outside">
              <ul className="flex flex-col">{block.outside_plan.map((p) => file(p))}</ul>
            </Group>
          )}
          {block.shared.length > 0 && (
            <Group title="Shared files changed" hint="CI, dependencies, lockfiles, files the repo marks as shared" testId="wtl-shared">
              <ul className="flex flex-col">{block.shared.map((p) => file(p))}</ul>
            </Group>
          )}
          {block.tests_removed.length > 0 && (
            <Group title="Test files deleted or renamed" testId="wtl-tests">
              <ul className="flex flex-col">
                {block.tests_removed.map((t) => file(t.path, t.status === 'D' ? <>{t.path} <span className="font-sans text-muted-foreground">(deleted)</span></> : <>{t.old_path ?? '?'} → {t.path}</>))}
              </ul>
            </Group>
          )}
          {withDev.length > 0 && <Group title="Deviations" testId="wtl-deviations"><Notes rounds={withDev} kind="deviations" many={many} /></Group>}
          {withUnsure.length > 0 && <Group title="Not verified" testId="wtl-unsure"><Notes rounds={withUnsure} kind="unsure" many={many} /></Group>}
          {stubs.length > 0 && (
            <Group title="Declared stubs" hint="stand-ins that wait on another ticket" testId="wtl-stubs">
              <ul className="space-y-1 text-sm">
                {stubs.map((s, i) => (
                  <li key={i} className="min-w-0 break-words">
                    <span className="font-mono text-xs break-all">{s.file}{s.line ? `:${s.line}` : ''}</span> waits on #{s.waits_on}: {s.what}
                    {s.requirement ? ` (requirement ${s.requirement}, declared by the Coder)` : ''}
                  </li>
                ))}
              </ul>
            </Group>
          )}
        </div>
      )}
    </section>
  )
}
