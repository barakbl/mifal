import { CircleCheckIcon, CircleXIcon } from 'lucide-react'
import type { CheckRunResult } from '@/lib/api/types'
import { formatDuration } from '@/lib/format-run'
import { cn } from '@/lib/utils'
import { SectionLabel } from './common'
import { JsonTree } from './JsonTree'

export function CheckResultView({ result }: { result: CheckRunResult }) {
  const pass = result.status === 'pass'
  const Icon = pass ? CircleCheckIcon : CircleXIcon
  return (
    <div className="space-y-4" data-testid="check-result">
      <div className={cn('flex items-start gap-3 rounded-lg border p-3', pass ? 'border-status-ok/30 bg-status-ok/5' : 'border-status-fail/30 bg-status-fail/5')}>
        <Icon className={cn('mt-0.5 size-6 shrink-0', pass ? 'text-status-ok-text' : 'text-status-fail-text')} aria-hidden />
        <div className="min-w-0 flex-1 space-y-1">
          <p className={cn('text-sm font-semibold', pass ? 'text-status-ok-text' : 'text-status-fail-text')}>{pass ? 'Passed' : 'Failed'}</p>
          <p className="text-[13px] leading-snug break-words">{result.summary || '—'}</p>
          <p className="flex flex-wrap gap-x-4 gap-y-0.5 pt-0.5 font-mono text-xs text-muted-foreground">
            <span>exit {result.exit_code ?? '—'}</span>
            <span>{formatDuration(result.duration_ms)}</span>
          </p>
        </div>
      </div>
      {result.error && (
        <p role="alert" className="rounded-lg border border-status-fail/30 bg-status-fail/5 px-3 py-2 text-xs text-status-fail-text">{result.error}</p>
      )}
      {Object.keys(result.details ?? {}).length > 0 && (
        <section className="space-y-1.5">
          <SectionLabel>Details</SectionLabel>
          <JsonTree value={result.details} />
        </section>
      )}
    </div>
  )
}
