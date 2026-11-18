import { CircleCheckIcon, MessageSquareWarningIcon } from 'lucide-react'
import type { Finding, FindingSeverity, VerdictOutput } from '@/lib/api/types'
import { cn } from '@/lib/utils'

export const SEVERITY: Record<FindingSeverity, { label: string; text: string; card: string; dot: string }> = {
  blocking: { label: 'Blocking', text: 'text-status-fail', card: 'border-status-fail/30 bg-status-fail/5', dot: 'bg-status-fail' },
  should_fix: { label: 'Should fix', text: 'text-status-warn', card: 'border-status-warn/35 bg-status-warn/5', dot: 'bg-status-warn' },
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

export function VerdictChip({ verdict, className }: { verdict: 'approve' | 'request_changes'; className?: string }) {
  const ok = verdict === 'approve'
  const Icon = ok ? CircleCheckIcon : MessageSquareWarningIcon
  return (
    <span
      className={cn(
        'inline-flex h-[22px] items-center gap-1 rounded-full px-2 text-xs font-medium ring-1 ring-inset',
        ok ? 'bg-status-ok/12 text-status-ok ring-status-ok/25' : 'bg-status-warn/15 text-status-warn ring-status-warn/30',
        className,
      )}
    >
      <Icon className="size-3.5" aria-hidden />
      {ok ? 'Approved' : 'Changes requested'}
    </span>
  )
}

function FindingCard({ f }: { f: Finding }) {
  const s = SEVERITY[f.severity]
  return (
    <li data-testid="finding" className={cn('rounded-lg border p-3', s.card)}>
      <p className="text-[13px] leading-snug font-medium">{f.summary}</p>
      {(f.file || f.reviewer) && (
        <p className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-xs text-muted-foreground">
          {f.file && <code className="font-mono break-all text-foreground/80">{f.file}{f.line != null ? `:${f.line}` : ''}</code>}
          {f.reviewer && <span>{f.reviewer}</span>}
        </p>
      )}
      {f.fix && (
        <div className="mt-2 rounded-md bg-background/70 px-2.5 py-1.5 text-xs ring-1 ring-foreground/5">
          <span className="font-medium text-muted-foreground">Suggested fix · </span>
          {f.fix}
        </div>
      )}
    </li>
  )
}

export function VerdictView({ verdict }: { verdict: VerdictOutput }) {
  const counts = countBySeverity(verdict.findings)
  return (
    <div className="space-y-4" data-testid="verdict-view">
      <div className="space-y-2 rounded-lg border bg-card p-3">
        <VerdictChip verdict={verdict.verdict} />
        <p className="text-[13px] leading-relaxed">{verdict.summary}</p>
      </div>
      {verdict.findings.length === 0 && <p className="text-sm text-muted-foreground">No findings.</p>}
      {ORDER.filter((k) => counts[k] > 0).map((k) => (
        <section key={k} aria-label={SEVERITY[k].label} className="space-y-2">
          <h4 className={cn('flex items-center gap-1.5 text-xs font-semibold', SEVERITY[k].text)}>
            <span className={cn('size-2 rounded-full', SEVERITY[k].dot)} aria-hidden />
            {SEVERITY[k].label}
            <span className="font-normal text-muted-foreground">{counts[k]}</span>
          </h4>
          <ul className="space-y-2">
            {verdict.findings.filter((f) => f.severity === k).map((f, i) => <FindingCard key={i} f={f} />)}
          </ul>
        </section>
      ))}
    </div>
  )
}
