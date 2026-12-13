// Prod verify on the board (docs/prod.md): the board's autonomy setting, the Approve deploy action, the paused banner
// and the release / prod link block of a card after the merge.
import { Hint } from '@/components/hint'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ExternalLinkIcon, PauseIcon, RocketIcon, RotateCcwIcon, ToggleLeftIcon, TriangleAlertIcon, Undo2Icon } from 'lucide-react'
import { toast } from 'sonner'
import { Link } from 'react-router'
import { useState } from 'react'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter,
  AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { api, qk } from '@/lib/api/client'
import type { BoardCard, CardVerify, ProdVerifyMode, RunStatus } from '@/lib/api/types'
import { SandboxHoldPanel, holdTitle } from './SandboxHold'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'

export const PROD_VERIFY_MODES: { value: ProdVerifyMode; label: string; help: string }[] = [
  { value: 'off', label: 'Off', help: 'Merged tasks are not deployed or verified.' },
  { value: 'ask', label: 'Ask before deploy', help: 'A person approves each deploy (board, run page or Telegram).' },
  { value: 'auto', label: 'Auto', help: 'Deploy and smoke-test every merge at once.' },
]

export function useProdVerify(workflow: string, enabled = true) {
  const repo = useRepoId()
  return useQuery({ queryKey: qk.prodVerify(repo, workflow), queryFn: () => api.getProdVerify(repo, workflow), enabled })
}

export function useSetProdVerify(workflow: string) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (mode: ProdVerifyMode) => api.setProdVerify(repo, workflow, mode),
    onSuccess: (settings) => qc.setQueryData(qk.prodVerify(repo, workflow), settings),
    onSettled: () => void qc.invalidateQueries({ queryKey: qk.workflowBoard(repo, workflow) }),
    onError: (e: Error) => toast.error('Could not save the Prod verify setting', { description: e.message }),
  })
}

export function useApproveDeploy(workflow: string | null | undefined) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ ticket, seq }: { ticket: string; seq: number }) => api.approveDeploy(repo, ticket, seq),
    onSuccess: () => toast.success('Deploy approved'),
    onError: (e: Error) => toast.error('Could not approve the deploy', { description: e.message }),
    onSettled: () => {
      if (workflow) void qc.invalidateQueries({ queryKey: qk.workflowBoard(repo, workflow) })
    },
  })
}

export function useCancelDeploy(workflow: string | null | undefined) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ ticket, seq }: { ticket: string; seq: number }) => api.cancelVerify(repo, ticket, seq),
    onSuccess: () => toast.success('Deploy cancelled'),
    onError: (e: Error) => toast.error('Could not cancel the deploy', { description: e.message }),
    onSettled: () => {
      if (workflow) void qc.invalidateQueries({ queryKey: qk.workflowBoard(repo, workflow) })
    },
  })
}

export type VerifyActionKind = 'rollback' | 'toggle-off' | 'retry-verify'

const VERIFY_ACTIONS: Record<VerifyActionKind, { label: string; done: string; confirm: string; button: string }> = {
  rollback: {
    label: 'Roll back now',
    done: 'Rolling prod back',
    confirm: 'Roll prod back to the last verified release? mifal runs the base smoke tests and merges a revert PR so main matches prod.',
    button: 'Roll back prod',
  },
  'toggle-off': { label: 'Toggle off', done: 'Turning the toggle off', confirm: 'Turn the feature toggle Off in prod?', button: 'Turn toggle off' },
  'retry-verify': { label: 'Retry verify', done: 'Verifying again', confirm: 'Deploy and verify the same merge again after the failure?', button: 'Retry verify' },
}

export function useVerifyAction(workflow: string | null | undefined) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ ticket, seq, action }: { ticket: string; seq: number; action: VerifyActionKind }) =>
      api.verifyAction(repo, ticket, seq, action),
    onSuccess: (_run, v) => toast.success(VERIFY_ACTIONS[v.action].done),
    onError: (e: Error, v) => toast.error(`${VERIFY_ACTIONS[v.action].label} failed`, { description: e.message }),
    onSettled: () => {
      if (workflow) void qc.invalidateQueries({ queryKey: qk.workflowBoard(repo, workflow) })
      void qc.invalidateQueries({ queryKey: qk.runsAll(repo) })
      void qc.invalidateQueries({ queryKey: ['repo', repo, 'run'] })
      void qc.invalidateQueries({ queryKey: qk.prod(repo) })
    },
  })
}

/** What the failure policy did to prod (docs/prod.md), as one line. */
export function recoveryText(v: { recovery: string | null; toggle: string | null; rolled_back_to: string | null; revert_pr: number | null; fix_seq: number | null }): string | null {
  const parts: string[] = []
  if (v.recovery === 'rolling_back') parts.push('Rolling prod back…')
  else if (v.recovery === 'toggling') parts.push(`Turning toggle ${v.toggle ?? ''} off…`)
  else if (v.recovery === 'toggled_off') parts.push(`Toggle ${v.toggle ?? ''} turned off`)
  else if (v.recovery === 'toggle_failed') parts.push('Toggle could not be turned off: see the run events')
  else if (v.recovery === 'rolled_back') parts.push(`Rolled back to ${v.rolled_back_to ?? 'the last verified release'}`)
  else if (v.recovery === 'rollback_failed') parts.push('Rollback failed: the repo is stopped')
  else if (v.recovery === 'revert_failed') parts.push('Revert PR could not be merged')
  else if (v.recovery === 'no_target') parts.push('No verified release to roll back to')
  else if (v.recovery === 'needs_you') parts.push('Failed again: needs you')
  if (v.revert_pr) parts.push(`revert PR #${v.revert_pr}`)
  if (v.fix_seq) parts.push(`fix run ${v.fix_seq}`)
  return parts.length ? parts.join(' · ') : null
}

/** Roll back now / Toggle off / Retry verify for a finished verify run; each asks first. */
export function VerifyActionButtons({
  ticket, seq, status, toggle, recovery, workflow, testPrefix,
}: {
  ticket: string
  seq: number
  status: RunStatus
  toggle: string | null
  recovery: string | null
  workflow: string | null | undefined
  testPrefix: string
}) {
  const act = useVerifyAction(workflow)
  const [asking, setAsking] = useState<VerifyActionKind | null>(null)
  const finished = status === 'failed' || status === 'succeeded' || status === 'cancelled'
  if (!finished) return null
  const running = recovery === 'rolling_back' || recovery === 'toggling'
  const safe = recovery === 'rolled_back'
  const kinds: { kind: VerifyActionKind; icon: typeof Undo2Icon }[] = []
  if (!safe && status !== 'cancelled') kinds.push({ kind: 'rollback', icon: Undo2Icon })
  if (toggle && !safe && recovery !== 'toggled_off' && status !== 'cancelled') kinds.push({ kind: 'toggle-off', icon: ToggleLeftIcon })
  if (status !== 'succeeded') kinds.push({ kind: 'retry-verify', icon: RotateCcwIcon })
  if (!kinds.length || running) return null
  return (
    <div className="flex flex-wrap gap-2" data-testid={`${testPrefix}-verify-actions`}>
      {kinds.map(({ kind, icon: Icon }) => (
        <Button
          key={kind}
          size="sm"
          variant={kind === 'rollback' ? 'destructive' : 'outline'}
          data-testid={`${testPrefix}-${kind}`}
          disabled={act.isPending}
          onClick={() => setAsking(kind)}
          className="h-8 w-fit max-md:h-11"
        >
          <Icon /> {VERIFY_ACTIONS[kind].label}
        </Button>
      ))}
      <AlertDialog open={asking !== null} onOpenChange={(o) => { if (!o) setAsking(null) }}>
        <AlertDialogContent data-testid={`${testPrefix}-verify-confirm-dialog`}>
          <AlertDialogHeader>
            <AlertDialogTitle>{asking ? VERIFY_ACTIONS[asking].label : ''}?</AlertDialogTitle>
            <AlertDialogDescription>{asking ? VERIFY_ACTIONS[asking].confirm : ''}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Keep as is</AlertDialogCancel>
            <AlertDialogAction
              data-testid={`${testPrefix}-verify-confirm`}
              variant={asking === 'rollback' ? 'destructive' : 'default'}
              onClick={() => {
                if (asking) act.mutate({ ticket, seq, action: asking })
                setAsking(null)
              }}
            >
              {asking ? VERIFY_ACTIONS[asking].button : ''}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}

/** The board's autonomy: Off / Ask before deploy / Auto. */
export function ProdVerifyControl({ workflow, mode }: { workflow: string; mode: ProdVerifyMode }) {
  const settings = useProdVerify(workflow)
  const save = useSetProdVerify(workflow)
  const current = save.isPending ? (save.variables ?? mode) : mode
  const unavailable = settings.data ? !settings.data.available : false
  return (
    <div className="flex items-center gap-1.5" data-testid="prod-verify-control">
      <RocketIcon className="size-3.5 text-node-prod" aria-hidden />
      <Select value={current} items={PROD_VERIFY_MODES} onValueChange={(v) => save.mutate(v as ProdVerifyMode)}>
        <SelectTrigger aria-label="Prod verify" data-testid="prod-verify-mode" className="h-8 w-auto min-w-36 max-md:h-11">
          <SelectValue />
        </SelectTrigger>
        <SelectContent alignItemWithTrigger={false}>
          {PROD_VERIFY_MODES.map((m) => (
            <SelectItem key={m.value} value={m.value} className="min-h-11 md:min-h-0">{m.label}</SelectItem>
          ))}
        </SelectContent>
      </Select>
      {unavailable && current !== 'off' && (
        <Hint text={"The repo has no .mifal/prod/ yet, so merges are not verified. Set it up in the repo's Production settings."}><span
          data-testid="prod-verify-unavailable"
          className="inline-flex items-center gap-1 text-xs text-status-warn-text"
        >
          <TriangleAlertIcon className="size-3.5" aria-hidden />
          No .mifal/prod/ yet
        </span></Hint>
      )}
    </div>
  )
}

/** "All deploys are paused": the global kill switch is on (Settings → Pause all deploys). */
export function DeploysPausedBanner() {
  return (
    <div
      role="status"
      data-testid="deploys-paused-banner"
      className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg bg-status-warn/10 px-3 py-2 text-sm ring-1 ring-status-warn/30 ring-inset"
    >
      <PauseIcon className="size-4 shrink-0 text-status-warn-text" aria-hidden />
      <span className="min-w-0 flex-1 basis-56">All deploys are paused. Verify runs wait before the deploy until the switch is turned off.</span>
      <Link to="/settings" className="text-sm font-medium text-brand underline-offset-2 hover:underline max-md:py-2 touch-target-inline">Open Settings</Link>
    </div>
  )
}

/** The card's state while the merged commit goes through its sandbox (docs/sandbox.md); null outside that stage. */
export function sandboxStateText(v: CardVerify): string | null {
  const sb = v.sandbox
  if (!sb || v.phase !== 'sandbox' || v.awaiting_approval || v.status === 'failed' || v.status === 'cancelled' || v.status === 'succeeded') return null
  if (sb.hold && v.status === 'waiting') return holdTitle({ name: sb.name, hold: sb.hold })
  if (sb.phase === 'smoke') return 'Smoke tests in the sandbox'
  if (sb.phase === 'down') return 'Stopping the sandbox'
  return `Starting in sandbox ${sb.name}`
}

/** Below a card after the merge: where its verify run is, the release, the prod link and Approve deploy. */
export function CardVerifyBlock({ card, workflow }: { card: BoardCard; workflow: string | null | undefined }) {
  const v = card.verify
  const repo = useRepoId()
  const approve = useApproveDeploy(workflow)
  const cancel = useCancelDeploy(workflow)
  if (!v) return null
  const cancelled = v.status === 'cancelled'
  const sandboxText = sandboxStateText(v)
  const hold = v.sandbox?.hold && v.status === 'waiting' ? v.sandbox : null
  const failed = v.status === 'failed' || cancelled
  return (
    <div data-testid={`verify-${card.number}`} data-status={v.status} className="flex flex-col gap-1.5 px-3 pb-3 text-xs text-muted-foreground">
      <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className="inline-flex items-center gap-1 rounded-full bg-node-prod/12 px-1.5 py-px text-[11px] font-medium text-foreground ring-1 ring-node-prod/25 ring-inset">
          <RocketIcon className="size-3" aria-hidden />
          {sandboxText ?? (v.awaiting_approval ? 'Waiting for approval' : cancelled ? 'Verify cancelled' : failed ? 'Verify failed' : v.status === 'succeeded' ? 'Verified' : v.status === 'queued' && v.phase === 'deploy' ? 'Queued to deploy' : v.phase === 'deploy' ? 'Deploying' : 'Verifying')}
        </span>
        {v.release && <span className="font-mono text-foreground/80" data-testid={`verify-release-${card.number}`}>{v.release}</span>}
        {v.url && (
          <a
            href={v.url}
            target="_blank"
            rel="noreferrer noopener"
            data-testid={`verify-url-${card.number}`}
            className="inline-flex items-center gap-1 text-brand underline-offset-2 hover:underline max-md:py-1.5"
          >
            Prod <ExternalLinkIcon className="size-3" aria-hidden />
          </a>
        )}
        <Link to={repoPath(repo, `/runs/${card.number}/${v.seq}`)} className="text-brand underline-offset-2 hover:underline max-md:py-1.5 touch-target-inline">
          View run {v.seq}
        </Link>
      </span>
      {failed && v.error && <span className="line-clamp-3 break-words text-status-fail-text" data-testid={`verify-error-${card.number}`}>{v.error.message}</span>}
      {recoveryText(v) && <span className="break-words text-foreground/80" data-testid={`verify-recovery-${card.number}`}>{recoveryText(v)}</span>}
      {hold && hold.hold && (
        <SandboxHoldPanel
          ticket={String(card.number)} seq={v.seq} workflow={workflow} testPrefix={`card-${card.number}`} compact
          hold={{ name: hold.name, hold: hold.hold, reason: hold.reason }}
        />
      )}
      <VerifyActionButtons
        ticket={String(card.number)} seq={v.seq} status={v.status} toggle={v.toggle} recovery={v.recovery}
        workflow={workflow} testPrefix={`card-${card.number}`}
      />
      {v.awaiting_approval && (
        <div className="flex flex-wrap gap-2">
        <Button
          size="sm"
          data-testid={`approve-deploy-${card.number}`}
          disabled={approve.isPending}
          onClick={() => approve.mutate({ ticket: String(card.number), seq: v.seq })}
          className={cn('h-8 w-fit max-md:h-11')}
        >
          <RocketIcon /> Approve deploy
        </Button>
        <Button
          size="sm"
          variant="outline"
          data-testid={`cancel-deploy-${card.number}`}
          disabled={cancel.isPending}
          onClick={() => {
            if (window.confirm('Cancel this deploy? The merged change will not be deployed or verified.')) cancel.mutate({ ticket: String(card.number), seq: v.seq })
          }}
          className="h-8 w-fit max-md:h-11"
        >
          Cancel deploy
        </Button>
        </div>
      )}
    </div>
  )
}
