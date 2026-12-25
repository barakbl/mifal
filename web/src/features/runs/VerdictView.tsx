import { Hint } from '@/components/hint'
import { CircleCheckIcon, MessageSquareWarningIcon } from 'lucide-react'
import type { Finding, FindingOutcome, FindingSeverity, SpecRow, SpecVerdict, VerdictOutput } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { SaveAsIdeaButton } from '@/features/ideas/SaveAsIdeaButton'

export const SEVERITY: Record<FindingSeverity, { label: string; text: string; card: string; dot: string }> = {
  blocking: { label: 'Blocking', text: 'text-status-fail-text', card: 'border-status-fail/30 bg-status-fail/5', dot: 'bg-status-fail' },
  should_fix: { label: 'Should fix', text: 'text-status-warn-text', card: 'border-status-warn/35 bg-status-warn/5', dot: 'bg-status-warn' },
  nice_to_have: { label: 'Nice to have', text: 'text-muted-foreground', card: 'bg-card', dot: 'bg-muted-foreground/50' },
}
const ORDER: FindingSeverity[] = ['blocking', 'should_fix', 'nice_to_have']

export function countBySeverity(findings: Finding[]): Record<FindingSeverity, number> {
  const c: Record<FindingSeverity, number> = { blocking: 0, should_fix: 0, nice_to_have: 0 }
  for (const f of findings) c[f.severity] += 1
  return c
}

/** "2 blocking · 1 should-fix" */
export function countsText(findings: Finding[]): string {
  const c = countBySeverity(findings)
  const parts: string[] = []
  if (c.blocking) parts.push(`${c.blocking} blocking`)
  if (c.should_fix) parts.push(`${c.should_fix} should-fix`)
  if (c.nice_to_have) parts.push(`${c.nice_to_have} nice-to-have`)
  return parts.join(' · ')
}

/** A reviewer that stayed shallow after its retry (issue #25): big diff, nothing read beyond the diff's files. */
export function ShallowBadge({ className }: { className?: string }) {
  return (
    <Hint text={"Big diff, and the reviewer opened nothing beyond the changed files and their tests, even after a retry"}><span
      data-testid="shallow-badge"
      className={cn('inline-flex min-h-[18px] items-center rounded-full bg-status-warn/15 px-1.5 text-xs font-medium text-status-warn-text ring-1 ring-inset ring-status-warn/30', className)}
    >
      <span className="max-sm:hidden">shallow review</span>
      <span className="sm:hidden" aria-label="shallow review">shallow</span>
    </span></Hint>
  )
}

export function VerdictChip({ verdict, className }: { verdict: 'approve' | 'request_changes'; className?: string }) {
  const ok = verdict === 'approve'
  const Icon = ok ? CircleCheckIcon : MessageSquareWarningIcon
  return (
    <span
      className={cn(
        'inline-flex h-[22px] items-center gap-1 rounded-full px-2 text-xs font-medium ring-1 ring-inset',
        ok ? 'bg-status-ok/12 text-status-ok-text ring-status-ok/25' : 'bg-status-warn/15 text-status-warn-text ring-status-warn/30',
        className,
      )}
    >
      <Icon className="size-3.5" aria-hidden />
      {ok ? 'Approved' : 'Changes requested'}
    </span>
  )
}

export const OUTCOME: Record<FindingOutcome, { label: string; title: string; cls: string }> = {
  fixed: { label: 'Fixed', title: 'Code changed after this round and the reviewer did not report it again', cls: 'bg-status-ok/12 text-status-ok-text ring-status-ok/25' },
  raised_again: { label: 'Raised again', title: 'The same reviewer raised it again in the next round', cls: 'bg-status-fail/10 text-status-fail-text ring-status-fail/25' },
  withdrawn: { label: 'Withdrawn', title: 'The reviewer did not report it again and nothing was changed', cls: 'bg-muted text-muted-foreground ring-foreground/10' },
  open_at_delivery: { label: 'Open at delivery', title: 'The run delivered with this finding still open', cls: 'bg-status-warn/15 text-status-warn-text ring-status-warn/30' },
  not_reached: { label: 'Not reached', title: 'The run ended before a fix round', cls: 'bg-muted text-muted-foreground ring-foreground/10' },
  follow_up: { label: 'Follow-up', title: 'Saved as a follow-up', cls: 'bg-muted text-muted-foreground ring-foreground/10' },
  ticket: { label: 'Ticket', title: 'The follow-up became a ticket', cls: 'bg-status-ok/12 text-status-ok-text ring-status-ok/25' },
  closed: { label: 'Closed', title: 'The follow-up was closed', cls: 'bg-muted text-muted-foreground ring-foreground/10' },
  duplicate_of: { label: 'Duplicate', title: 'Another reviewer reported the same problem; the join merged them into one finding', cls: 'bg-muted text-muted-foreground ring-foreground/10' },
  not_confirmed: { label: 'Not confirmed', title: 'The checker read the code and did not find this problem; it was not sent to the Coder', cls: 'bg-muted text-muted-foreground ring-foreground/10' },
}

function FindingCard({ f, ticket }: { f: Finding; ticket?: string }) {
  const s = SEVERITY[f.severity]
  return (
    <li data-testid="finding" className={cn('rounded-lg border p-3', s.card)}>
      <div className="flex items-start justify-between gap-2">
        <p className="min-w-0 text-[13px] leading-snug font-medium">{f.summary}</p>
        {(f.raised ?? 1) >= 2 && (
          <Hint text="The reviewer raised this same finding in several rounds in a row; it is still not addressed"><span
            role="img"
            data-testid="finding-raised"
            aria-label={`raised ${f.raised} times in a row, not addressed`}
            className="inline-flex min-h-[18px] shrink-0 items-center rounded-full bg-status-fail/10 px-1.5 text-xs font-medium text-status-fail-text ring-1 ring-inset ring-status-fail/25"
          >
            raised {f.raised}×
          </span></Hint>
        )}
        {f.outcome && OUTCOME[f.outcome] && (
          <Hint text={OUTCOME[f.outcome].title}><span
            data-testid="finding-outcome"
            className={cn('inline-flex min-h-[18px] shrink-0 items-center rounded-full px-1.5 text-xs font-medium ring-1 ring-inset', OUTCOME[f.outcome].cls)}
          >
            {OUTCOME[f.outcome].label}
          </span></Hint>
        )}
      </div>
      {(f.file || f.reviewer) && (
        <p className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-xs text-muted-foreground">
          {f.file && <code className="font-mono break-all text-foreground/80">{f.file}{f.line != null ? `:${f.line}` : ''}</code>}
          {(f.reviewers?.length ? f.reviewers.join(', ') : f.reviewer) && <span>{f.reviewers?.length ? f.reviewers.join(', ') : f.reviewer}</span>}
        </p>
      )}
      {f.fix && (
        <div className="mt-2 rounded-md bg-background/70 px-2.5 py-1.5 text-xs ring-1 ring-foreground/5">
          <span className="font-medium text-muted-foreground">Suggested fix · </span>
          {f.fix}
        </div>
      )}
      {f.check?.status === 'not_confirmed' && (
        <div data-testid="finding-not-confirmed" className="mt-2 text-xs text-muted-foreground">
          <p><span className="font-medium text-foreground/80">Not confirmed: </span>{f.check.reason.trim() || 'No reason given.'}</p>
          {f.check.looked_at.length > 0 && <p className="mt-0.5">Looked at: <span className="font-mono break-all">{f.check.looked_at.join(', ')}</span></p>}
        </div>
      )}
      {f.evidence && f.evidence.length > 0 && (
        <p data-testid="finding-evidence" className="mt-2 text-xs text-muted-foreground">
          <span className="font-medium">Evidence · </span>
          {f.evidence.map((x, i) => <code key={i} className="mr-2 font-mono break-all text-foreground/80">{x}</code>)}
        </p>
      )}
      {ticket && <SaveAsIdeaButton className="mt-1.5 -ml-2" text={f.fix ? `${f.summary}\n\n${f.fix}` : f.summary} detail={`run #${ticket} · reviewer finding`} />}
    </li>
  )
}

function EvidenceList({ title, items, mono, testId }: { title: string; items: string[]; mono?: boolean; testId: string }) {
  return (
    <section aria-label={title} data-testid={testId} className="space-y-1">
      <h4 className="text-xs font-semibold text-muted-foreground">{title} <span className="font-normal">{items.length}</span></h4>
      <ul className="space-y-1">
        {items.map((x, i) => (
          <li key={i} className={cn('text-xs leading-snug break-words', mono && 'font-mono text-foreground/80')}>{x}</li>
        ))}
      </ul>
    </section>
  )
}

export const SPEC_VERDICT: Record<SpecVerdict, { label: string; cls: string }> = {
  met: { label: 'Met', cls: 'bg-status-ok/12 text-status-ok-text ring-status-ok/25' },
  partial: { label: 'Partial', cls: 'bg-status-warn/15 text-status-warn-text ring-status-warn/30' },
  missing: { label: 'Missing', cls: 'bg-status-fail/10 text-status-fail-text ring-status-fail/25' },
  cant_verify: { label: "Can't verify", cls: 'bg-muted text-muted-foreground ring-foreground/10' },
}

/** The Spec review's coverage: one row per requirement with its verdict and evidence (stacked cards on a phone). */
export function SpecCoverage({ rows }: { rows: SpecRow[] }) {
  const met = rows.filter((r) => r.verdict === 'met').length
  return (
    <section aria-label="Spec coverage" data-testid="spec-coverage" className="space-y-2">
      <h4 className="text-xs font-semibold text-muted-foreground">
        Spec coverage <span className="font-normal" data-testid="spec-coverage-count">{met} of {rows.length} met</span>
      </h4>
      <ul className="divide-y overflow-hidden rounded-lg border bg-card">
        {rows.map((r, i) => {
          const s = SPEC_VERDICT[r.verdict] ?? SPEC_VERDICT.cant_verify
          return (
            <li key={i} data-testid="spec-row" className="grid gap-1.5 p-3 sm:grid-cols-[minmax(0,10rem)_auto_minmax(0,1fr)] sm:items-start sm:gap-3">
              <p className="text-[13px] leading-snug font-medium break-words">{r.requirement}</p>
              <span
                data-testid="spec-verdict"
                className={cn('inline-flex min-h-[18px] w-fit items-center rounded-full px-1.5 text-xs font-medium ring-1 ring-inset', s.cls)}
              >
                {r.stub != null ? (r.stub ? `stub → ${r.stub}` : 'stub') : s.label}
              </span>
              <div className="min-w-0 space-y-1 text-xs text-muted-foreground">
                {r.why && <p className="leading-snug">{r.why}</p>}
                {r.evidence.length > 0 && (
                  <p data-testid="spec-evidence">
                    {r.evidence.map((x, j) => <code key={j} className="mr-2 font-mono break-all text-foreground/80">{x}</code>)}
                  </p>
                )}
              </div>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

export function VerdictView({ verdict, ticket }: { verdict: VerdictOutput; ticket?: string }) {
  const counts = countBySeverity(verdict.findings)
  const filesRead = verdict.files_read ?? []
  const claims = verdict.claims_checked ?? []
  const spec = verdict.spec ?? []
  return (
    <div className="space-y-4" data-testid="verdict-view">
      <div className="space-y-2 rounded-lg border bg-card p-3">
        <VerdictChip verdict={verdict.verdict} />
        <p className="text-[13px] leading-relaxed">{verdict.summary}</p>
      </div>
      {spec.length > 0 && <SpecCoverage rows={spec} />}
      {verdict.findings.length === 0 && <p className="text-sm text-muted-foreground">No findings.</p>}
      {ORDER.filter((k) => counts[k] > 0).map((k) => (
        <section key={k} aria-label={SEVERITY[k].label} className="space-y-2">
          <h4 className={cn('flex items-center gap-1.5 text-xs font-semibold', SEVERITY[k].text)}>
            <span className={cn('size-2 rounded-full', SEVERITY[k].dot)} aria-hidden />
            {SEVERITY[k].label}
            <span className="font-normal text-muted-foreground">{counts[k]}</span>
          </h4>
          <ul className="space-y-2">
            {verdict.findings.filter((f) => f.severity === k).map((f, i) => <FindingCard key={i} f={f} ticket={ticket} />)}
          </ul>
        </section>
      ))}
      {(filesRead.length > 0 || claims.length > 0) && (
        <div className="space-y-3 rounded-lg border border-dashed p-3" data-testid="verdict-evidence">
          {filesRead.length > 0 && <EvidenceList title="Read beyond the diff" items={filesRead} mono testId="verdict-files-read" />}
          {claims.length > 0 && <EvidenceList title="Claims checked" items={claims} testId="verdict-claims" />}
        </div>
      )}
    </div>
  )
}
