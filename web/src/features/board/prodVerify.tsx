// Prod verify on the board (docs/prod.md): the board's autonomy setting, the Approve deploy action, the paused banner
// and the release / prod link block of a card after the merge.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ExternalLinkIcon, PauseIcon, RocketIcon, TriangleAlertIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { api, qk } from '@/lib/api/client'
import type { BoardCard, ProdVerifyMode } from '@/lib/api/types'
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
        <span
          data-testid="prod-verify-unavailable"
          title="The repo has no .mifal/prod/ yet, so merges are not verified. Set it up in the repo's Production settings."
          className="inline-flex items-center gap-1 text-xs text-status-warn"
        >
          <TriangleAlertIcon className="size-3.5" aria-hidden />
          No .mifal/prod/ yet
        </span>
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
      <PauseIcon className="size-4 shrink-0 text-status-warn" aria-hidden />
      <span className="min-w-0 flex-1 basis-56">All deploys are paused. Verify runs wait before the deploy until the switch is turned off.</span>
      <Link to="/settings" className="text-sm font-medium text-brand underline-offset-2 hover:underline max-md:py-2">Open Settings</Link>
    </div>
  )
}

/** Below a card after the merge: where its verify run is, the release, the prod link and Approve deploy. */
export function CardVerifyBlock({ card, workflow }: { card: BoardCard; workflow: string | null | undefined }) {
  const v = card.verify
  const repo = useRepoId()
  const approve = useApproveDeploy(workflow)
  const cancel = useCancelDeploy(workflow)
  if (!v) return null
  const cancelled = v.status === 'cancelled'
  const failed = v.status === 'failed' || cancelled
  return (
    <div data-testid={`verify-${card.number}`} data-status={v.status} className="flex flex-col gap-1.5 px-3 pb-3 text-xs text-muted-foreground">
      <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className="inline-flex items-center gap-1 rounded-full bg-node-prod/12 px-1.5 py-px text-[11px] font-medium text-foreground ring-1 ring-node-prod/25 ring-inset">
          <RocketIcon className="size-3" aria-hidden />
          {v.awaiting_approval ? 'Waiting for approval' : cancelled ? 'Verify cancelled' : failed ? 'Verify failed' : v.status === 'succeeded' ? 'Verified' : v.status === 'queued' && v.phase === 'deploy' ? 'Queued to deploy' : v.phase === 'deploy' ? 'Deploying' : 'Verifying'}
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
        <Link to={repoPath(repo, `/runs/${card.number}/${v.seq}`)} className="text-brand underline-offset-2 hover:underline max-md:py-1.5">
          View run {v.seq}
        </Link>
      </span>
      {failed && v.error && <span className="line-clamp-3 break-words text-status-fail" data-testid={`verify-error-${card.number}`}>{v.error.message}</span>}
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
