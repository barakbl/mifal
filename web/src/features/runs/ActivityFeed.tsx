import { Hint } from '@/components/hint'
import {
  AlertTriangleIcon, GitBranchIcon, GitCommitHorizontalIcon, GitPullRequestIcon, InfoIcon, MessageSquareIcon, PlayIcon,
  TagIcon, TimerOffIcon, UploadIcon, FlagIcon, type LucideIcon,
} from 'lucide-react'
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Skeleton } from '@/components/ui/skeleton'
import { api, qk } from '@/lib/api/client'
import type { RunEvent, RunEventType } from '@/lib/api/types'
import { formatRelative } from '@/lib/format-run'
import { RefLink } from '@/features/logs/RefLink'
import { useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'

/** A message with `backticked` parts shown as inline code (the server writes label and check names that way). */
export function InlineCode({ text }: { text: string }) {
  return (
    <>
      {text.split(/`([^`]+)`/).map((part, i) =>
        i % 2 ? <code key={i} className="rounded bg-muted px-1 font-mono text-[12px]">{part}</code> : part)}
    </>
  )
}

const ICON: Record<RunEventType, { icon: LucideIcon; tone: string }> = {
  'run.created': { icon: FlagIcon, tone: 'text-muted-foreground' },
  'run.started': { icon: PlayIcon, tone: 'text-status-active-text' },
  'run.resumed': { icon: PlayIcon, tone: 'text-status-warn-text' },
  'run.finished': { icon: FlagIcon, tone: 'text-status-ok-text' },
  'step.started': { icon: PlayIcon, tone: 'text-muted-foreground' },
  'step.finished': { icon: FlagIcon, tone: 'text-muted-foreground' },
  'label.added': { icon: TagIcon, tone: 'text-node-join' },
  'label.removed': { icon: TagIcon, tone: 'text-muted-foreground' },
  'label.request': { icon: TagIcon, tone: 'text-status-warn-text' },
  'label.reverted': { icon: TagIcon, tone: 'text-status-warn-text' },
  'model.changed': { icon: TagIcon, tone: 'text-node-agent' },
  'model.applied': { icon: TagIcon, tone: 'text-node-agent' },
  'inspector.note': { icon: MessageSquareIcon, tone: 'text-node-agent' },
  'inspector.note_hidden': { icon: MessageSquareIcon, tone: 'text-muted-foreground' },
  'comment.created': { icon: MessageSquareIcon, tone: 'text-node-agent' },
  'comment.updated': { icon: MessageSquareIcon, tone: 'text-node-agent' },
  'pr.opened': { icon: GitPullRequestIcon, tone: 'text-status-ok-text' },
  'pr.replied': { icon: GitPullRequestIcon, tone: 'text-node-agent' },
  'git.commit': { icon: GitCommitHorizontalIcon, tone: 'text-node-check' },
  'git.push': { icon: UploadIcon, tone: 'text-node-check' },
  'limit.hit': { icon: TimerOffIcon, tone: 'text-status-fail-text' },
  error: { icon: AlertTriangleIcon, tone: 'text-status-fail-text' },
  warning: { icon: AlertTriangleIcon, tone: 'text-status-warn-text' },
  info: { icon: InfoIcon, tone: 'text-muted-foreground' },
  'umbrella.log': { icon: InfoIcon, tone: 'text-muted-foreground' },
  'stack.restacked': { icon: GitBranchIcon, tone: 'text-node-check' },
  'stack.retargeted': { icon: GitBranchIcon, tone: 'text-status-ok-text' },
  'stack.paused': { icon: AlertTriangleIcon, tone: 'text-status-warn-text' },
  'stack.resumed': { icon: PlayIcon, tone: 'text-status-active-text' },
  'run.held': { icon: AlertTriangleIcon, tone: 'text-status-warn-text' },
  'run.released': { icon: PlayIcon, tone: 'text-status-active-text' },
  'usage_limit.hit': { icon: TimerOffIcon, tone: 'text-status-warn-text' },
  'usage_limit.paused': { icon: TimerOffIcon, tone: 'text-status-warn-text' },
  'usage_limit.resumed': { icon: PlayIcon, tone: 'text-status-active-text' },
}

function Chips({ e }: { e: RunEvent }) {
  const label = typeof e.data.label === 'string' ? e.data.label : null
  const sha = typeof e.data.sha === 'string' ? e.data.sha : null
  const branch = typeof e.data.branch === 'string' ? e.data.branch : null
  return (
    <>
      {label && <span className="rounded-full bg-node-join/12 px-2 py-0.5 font-mono text-[11px] text-node-join">{label}</span>}
      {sha && <span className="rounded bg-muted px-1.5 py-0.5 font-mono text-[11px]">{sha.slice(0, 7)}</span>}
      {branch && <span className="inline-flex items-center gap-1 rounded bg-muted px-1.5 py-0.5 font-mono text-[11px]"><GitBranchIcon className="size-3" />{branch}</span>}
    </>
  )
}

/** Step start/finish lines repeat the timeline and status-comment edits are noise: hidden unless "All" is picked. */
const DETAIL_TYPES = new Set<RunEventType>(['step.started', 'step.finished', 'comment.updated'])

function clock(ts: string): string {
  const d = new Date(ts)
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

export function ActivityFeed({ ticket, seq }: { ticket: string; seq: number }) {
  const repo = useRepoId()
  const q = useQuery({ queryKey: qk.runEvents(repo, ticket, seq), queryFn: () => api.getRunEvents(repo, ticket, seq) })
  const [all, setAll] = useState(false)
  if (q.isPending) return <div className="space-y-3" aria-busy="true">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-9 w-full" />)}</div>
  if (q.isError) return <p className="py-6 text-center text-sm text-muted-foreground">Could not load the activity. <button className="underline" onClick={() => void q.refetch()}>Retry</button></p>
  if (q.data.length === 0) return <p className="py-8 text-center text-sm text-muted-foreground">No activity yet.</p>
  const shown = all ? q.data : q.data.filter((e) => !DETAIL_TYPES.has(e.type))
  const hidden = q.data.length - shown.length
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs text-muted-foreground">
          {all ? `${q.data.length} events, newest first` : 'Labels, comments, commits, pushes, the pull request and errors, newest first'}
        </p>
        <div role="group" aria-label="Activity filter" className="inline-flex rounded-lg border bg-muted/40 p-0.5 text-xs">
          {([['highlights', false], ['all', true]] as const).map(([label, value]) => (
            <button
              key={label}
              type="button"
              aria-pressed={all === value}
              data-testid={`activity-filter-${label}`}
              onClick={() => setAll(value)}
              className={cn(
                'rounded-md px-2.5 py-1 font-medium capitalize outline-none focus-visible:ring-2 focus-visible:ring-ring/50 max-md:min-h-9',
                all === value ? 'bg-background text-foreground shadow-sm' : 'text-muted-foreground hover:text-foreground',
              )}
            >
              {label === 'all' ? `All${hidden ? ` · ${q.data.length}` : ''}` : 'Highlights'}
            </button>
          ))}
        </div>
      </div>
    <ol data-testid="activity-feed" className="relative space-y-0.5">
      {[...shown].reverse().map((e, i) => {
        const m = ICON[e.type] ?? ICON.info
        const Icon = m.icon
        return (
          <li key={`${e.ts}-${i}`} className="group/li relative flex gap-3 pb-3">
            <span aria-hidden className="absolute top-6 bottom-0 left-[11px] w-px bg-border group-last/li:hidden" />
            <span className={cn('relative z-[1] mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-full bg-muted ring-2 ring-background', m.tone)}><Icon className="size-3.5" aria-hidden /></span>
            <div className="min-w-0 flex-1">
              <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px] leading-snug"><span className="break-words"><InlineCode text={e.message || e.type} /></span><Chips e={e} /></p>
              <p className="mt-0.5 text-[11px] text-muted-foreground"><Hint text={new Date(e.ts).toLocaleString()}><time dateTime={e.ts} className="tabular-nums">{clock(e.ts)}</time></Hint> · {formatRelative(e.ts)} · <span className="font-mono">{e.type}</span></p>
              {(e.refs ?? []).length > 0 && (
                <p className="mt-1 flex flex-wrap gap-1.5 text-[11px] text-muted-foreground">
                  {e.refs!.map((r) => <RefLink key={r} refId={r} testId="event-ref" />)}
                </p>
              )}
            </div>
          </li>
        )
      })}
    </ol>
    </div>
  )
}
