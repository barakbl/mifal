// The "Check findings" step: what the checker said about each blocking finding.
import type { CheckStatus, FindingsCheckGroup, FindingsCheckReport } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { Hint } from '@/components/hint'
import { SectionLabel } from './common'

const STATUS: Record<CheckStatus, { label: string; cls: string; title: string }> = {
  confirmed: { title: 'The checker confirmed the problem: the reviewer was right', label: 'Confirmed', cls: 'bg-status-warn/15 text-status-warn-text ring-status-warn/30' },
  not_confirmed: { title: 'The checker did not find this problem in the code', label: 'Not confirmed', cls: 'bg-muted text-muted-foreground ring-foreground/10' },
  unclear: { title: 'The checker could not tell', label: 'Unclear', cls: 'bg-status-warn/15 text-status-warn-text ring-status-warn/30' },
}

function GroupRow({ g }: { g: FindingsCheckGroup }) {
  const s = STATUS[g.check.status]
  const reason = g.check.reason.trim()
  return (
    <li data-testid="findings-check-item" className="rounded-lg border bg-card p-3">
      <div className="flex items-start justify-between gap-2">
        <p className="min-w-0 text-sm font-medium break-words">{g.summary}</p>
        <Hint text={s.title} side="left"><span data-testid="findings-check-status" className={cn('inline-flex h-[18px] shrink-0 items-center rounded-full px-1.5 text-[10.5px] font-medium ring-1 ring-inset', s.cls)}>{s.label}</span></Hint>
      </div>
      <p className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-xs text-muted-foreground">
        {g.file && <code className="font-mono break-all text-foreground/80">{g.file}{g.line != null ? `:${g.line}` : ''}</code>}
        {g.reviewers.length > 0 && <span data-testid="findings-check-reviewers">{g.reviewers.join(', ')}</span>}
      </p>
      {(reason || g.check.status === 'not_confirmed') && (
        <p data-testid="findings-check-reason" className="mt-2 text-xs text-muted-foreground">
          <span className="font-medium text-foreground/80">{g.check.status === 'not_confirmed' ? 'Not confirmed: ' : 'Checker: '}</span>
          {reason || (g.check.status === 'not_confirmed' ? 'No reason given.' : '')}
        </p>
      )}
      {g.check.looked_at.length > 0 && (
        <p className="mt-1 text-xs text-muted-foreground">Looked at: <span className="font-mono">{g.check.looked_at.join(', ')}</span></p>
      )}
    </li>
  )
}

export function FindingsCheckView({ report }: { report: FindingsCheckReport }) {
  return (
    <div className="space-y-3" data-testid="findings-check-view">
      {report.error && <p className="text-xs text-muted-foreground">The check did not finish ({report.error}). Every finding stayed as the reviewers gave it.</p>}
      {!report.error && report.findings.length === 0 && <p data-testid="findings-check-empty" className="text-xs text-muted-foreground">Nothing to show yet.</p>}
      {report.findings.length > 0 && (
        <section className="space-y-1.5" aria-label="Checked findings">
          <SectionLabel>Blocking findings checked</SectionLabel>
          <ul className="space-y-2">{report.findings.map((g) => <GroupRow key={g.id} g={g} />)}</ul>
        </section>
      )}
    </div>
  )
}
