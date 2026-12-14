// Shared visuals: kind icons, step-role colours, board colour chip.
import { Hint } from '@/components/hint'
import { CircleDotIcon, RadarIcon, GitMergeIcon, GitPullRequestIcon, RocketIcon, SearchIcon, SearchCheckIcon, type LucideIcon } from 'lucide-react'
import type { DashLane, DashRun, MergeStageRecord, MergeStageStep } from '@/lib/api/types'
import { WORKFLOW_COLOR_CLASSES } from '@/lib/workflow-style'
import { cn } from '@/lib/utils'

export interface KindInfo { label: string; icon: LucideIcon }
export function kindInfo(run: Pick<DashRun, 'kind' | 'feedback_kind'>): KindInfo {
  if (run.kind === 'explore') return { label: 'Explore', icon: SearchIcon }
  if (run.kind === 'verify') return { label: 'Prod verify', icon: RocketIcon }
  if (run.kind === 'umbrella') return { label: 'Inspector', icon: RadarIcon }
  if (run.kind === 'review') return { label: 'Review', icon: SearchCheckIcon }
  if (run.kind === 'feedback' && run.feedback_kind === 'verify') return { label: 'Verify fix', icon: RocketIcon }
  if (run.kind === 'feedback' && run.feedback_kind === 'sendback') return { label: 'Sent back', icon: GitPullRequestIcon }
  if (run.kind === 'feedback') return run.feedback_kind === 'conflict' ? { label: 'Conflict', icon: GitMergeIcon } : { label: 'PR feedback', icon: GitPullRequestIcon }
  return { label: 'Issue', icon: CircleDotIcon }
}

export function KindIcon({ run, className }: { run: Pick<DashRun, 'kind' | 'feedback_kind'>; className?: string }) {
  const { icon: Icon, label } = kindInfo(run)
  return <Icon aria-label={label} role="img" className={cn('size-3.5 shrink-0', className)} />
}

/** Segment colour per agent role (checks and unknown roles get neutral tones). */
export function roleColor(role: string | null, nodeType?: string): string {
  switch (role) {
    case 'planner': return 'bg-node-end'
    case 'coder': return 'bg-node-agent'
    case 'reviewer': return 'bg-node-join'
    case 'explorer': return 'bg-node-start'
    case 'researcher': return 'bg-node-research'
    case 'repairer': return 'bg-status-warn'
    case 'skills': return 'bg-brand' // skill turns in chats: the spend breakdown's own entry
    case null: return nodeType === 'check' ? 'bg-node-check' : 'bg-muted-foreground/50'
    default: return 'bg-muted-foreground/50'
  }
}
export const roleLabel = (role: string | null, nodeType?: string) => role ?? (nodeType === 'check' ? 'check' : nodeType === 'review' ? 'user review' : (nodeType ?? 'step'))

export function BoardChip({ lane, className }: { lane: Pick<DashLane, 'repo_name' | 'workflow' | 'explore'>; className?: string }) {
  const c = WORKFLOW_COLOR_CLASSES[lane.workflow.color as keyof typeof WORKFLOW_COLOR_CLASSES] ?? WORKFLOW_COLOR_CLASSES.slate
  return (
    <Hint text={`${lane.repo_name}${lane.explore ? '' : ` / ${lane.workflow.name}`}`}><span className={cn('inline-flex h-[18px] max-w-full items-center gap-1 rounded-full px-1.5 text-[10.5px] font-medium', c.bg, c.fg, className)}>
      <span aria-hidden className={cn('size-1.5 shrink-0 rounded-full', c.dot)} />
      <span className="truncate">{lane.repo_name}{lane.explore ? '' : ` / ${lane.workflow.name}`}</span>
    </span></Hint>
  )
}

export const laneLabel = (l: Pick<DashLane, 'issue_number' | 'explore'>) => (l.explore ? 'explore' : `#${l.issue_number}`)

/** Solid bar colour per run status (the --status-* tokens, via the shared STATUS_META classes). */
export const BAR_BG: Record<DashRun['status'], string> = {
  queued: 'bg-status-idle/60',
  running: 'bg-status-active',
  waiting: 'bg-brand',
  succeeded: 'bg-status-ok',
  failed: 'bg-status-fail',
  cancelled: 'bg-muted-foreground/50',
  interrupted: 'bg-status-warn',
}

/** Merge-stage colours: one --stage-merge token family (the "merge" colour), a shade per step status; a failure keeps the fail red. */
export const STAGE_STEP_BG: Record<MergeStageStep['status'], string> = {
  running: 'bg-stage-merge/70',
  succeeded: 'bg-stage-merge',
  failed: 'bg-status-fail',
  skipped: 'bg-stage-merge-soft',
}
export const STAGE_BG: Record<MergeStageRecord['status'], string> = {
  running: 'bg-stage-merge/70',
  succeeded: 'bg-stage-merge',
  failed: 'bg-status-fail',
}
/** The fill of a stage without steps: amber while it waits for CI, not the failure red. */
export function stageBg(stage: Pick<MergeStageRecord, 'status' | 'waiting'>): string {
  return stage.waiting ? 'bg-status-warn' : STAGE_BG[stage.status]
}
export const STAGE_LABEL: Record<MergeStageRecord['status'], string> = { running: 'Merging', succeeded: 'Merged', failed: 'Merge failed' }
/** The label of a stage: a stage that waits for CI is not a failure. */
export function stageStatusLabel(stage: Pick<MergeStageRecord, 'status' | 'waiting'>): string {
  return stage.waiting ? 'Waiting for CI' : STAGE_LABEL[stage.status]
}
