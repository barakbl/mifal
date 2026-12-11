import { Hint } from '@/components/hint'
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ChevronRightIcon, PackageIcon } from 'lucide-react'
import { StatusIcon } from '@/components/run-status'
import { Skeleton } from '@/components/ui/skeleton'
import { api, qk } from '@/lib/api/client'
import type { SetupRecord, StepStatus } from '@/lib/api/types'
import { formatDuration } from '@/lib/format-run'
import { useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { CodeBlock, CopyButton } from './common'

const STEP_STATUS: Record<SetupRecord['status'], StepStatus> = { running: 'running', pass: 'succeeded', fail: 'failed', skipped: 'skipped' }
const LABEL: Record<SetupRecord['status'], string> = { running: 'Installing…', pass: 'Installed', fail: 'Setup failed', skipped: 'Setup skipped' }

function SetupLog({ ticket, seq }: { ticket: string; seq: number }) {
  const repo = useRepoId()
  const q = useQuery({ queryKey: qk.setupLog(repo, ticket, seq), queryFn: () => api.getSetupLog(repo, ticket, seq), staleTime: 15_000 })
  if (q.isPending) return <Skeleton className="h-20 w-full" aria-label="Loading setup log" />
  if (q.isError) return <p className="text-xs text-muted-foreground">The setup log is not available.</p>
  return q.data.trim() ? (
    <div className="relative">
      <CopyButton text={q.data} label="Copy setup log" className="absolute top-1 right-3 z-[1] bg-muted/80" />
      <CodeBlock maxHeight="max-h-80">{q.data}</CodeBlock>
    </div>
  ) : <p className="rounded-md bg-muted/50 px-3 py-2 text-xs text-muted-foreground italic">The log is empty.</p>
}

/** The dependency install that runs before the first step: status, command, duration and its log. */
export function SetupRow({ setup, ticket, seq }: { setup: SetupRecord; ticket: string; seq: number }) {
  const [open, setOpen] = useState(setup.status === 'fail')
  const skipped = setup.status === 'skipped'
  const hasLog = !!setup.log
  return (
    <div data-testid="setup-row" data-status={setup.status} className={cn('overflow-hidden rounded-lg border bg-card', skipped && 'border-dashed bg-card/50', setup.status === 'fail' && 'border-status-fail/40', setup.status === 'running' && 'border-status-active/40')}>
      <button
        type="button"
        data-testid="setup-toggle"
        disabled={!hasLog}
        aria-expanded={hasLog ? open : undefined}
        aria-controls={hasLog && open ? `setup-log-${ticket}-${seq}` : undefined}
        onClick={() => setOpen((o) => !o)}
        className="flex w-full flex-wrap items-center gap-x-2 gap-y-1 px-3 py-2 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:ring-inset enabled:hover:bg-muted/40"
      >
        <StatusIcon status={STEP_STATUS[setup.status]} className="size-4" />
        <span className="flex size-5 shrink-0 items-center justify-center rounded-md bg-muted text-muted-foreground"><PackageIcon className="size-3" aria-hidden /></span>
        <span className="text-sm font-medium">Setup</span>
        <span className={cn('text-xs', setup.status === 'fail' ? 'text-status-fail-text' : 'text-muted-foreground')}>{LABEL[setup.status]}</span>
        <span className="ml-auto flex items-center gap-2">
          {setup.duration_ms != null && <span className="font-mono text-xs text-muted-foreground tabular-nums">{formatDuration(setup.duration_ms)}</span>}
          {hasLog && <ChevronRightIcon className={cn('size-4 text-muted-foreground transition-transform motion-reduce:transition-none', open && 'rotate-90')} aria-hidden />}
        </span>
        {setup.command && (
          <Hint focusable={false} text={setup.command}><code data-testid="setup-command" className="basis-full truncate pl-6 font-mono text-xs text-muted-foreground">{setup.command}</code></Hint>
        )}
        {setup.summary && <Hint focusable={false} text={setup.summary}><span className="basis-full truncate pl-6 text-xs text-muted-foreground">{setup.summary}</span></Hint>}
      </button>
      {hasLog && open && (
        <div id={`setup-log-${ticket}-${seq}`} className="border-t bg-background/40 px-3 py-3">
          <SetupLog ticket={ticket} seq={seq} />
        </div>
      )}
    </div>
  )
}
