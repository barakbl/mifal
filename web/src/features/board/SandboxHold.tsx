// The sandbox hold of a verify run (docs/sandbox.md): prod is not deployed, and you decide. Shown on the board card and
// on the run page. Deploying without a passed sandbox needs a typed "yes", as on the Deploy screen.
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { RocketIcon, RotateCcwIcon, SquareIcon, WrenchIcon } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { ConfirmSheet, TypedYesConfirm } from '@/components/confirm-sheet'
import { Button, buttonVariants } from '@/components/ui/button'
import { api, qk } from '@/lib/api/client'
import type { SandboxDecisionAction, SandboxHold } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'

export interface HoldView {
  name: string
  hold: SandboxHold
  reason: string
  checks?: string[]
  log_tail?: string
}

const DONE: Record<SandboxDecisionAction, string> = {
  deploy_anyway: 'Deploying without a passed sandbox',
  deploy_without_sandbox: 'Deploying without the sandbox',
  fix: 'Starting a fix run',
  retry: 'Trying the sandbox again',
  stop: 'Stopped',
}

export function holdTitle(h: { name: string; hold: SandboxHold }): string {
  return h.hold === 'smoke_failed' ? `Waiting for you: sandbox smoke failed` : `Waiting for you: sandbox ${h.name} could not start`
}

export function useSandboxDecision(workflow: string | null | undefined) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ ticket, seq, action, confirm }: { ticket: string; seq: number; action: SandboxDecisionAction; confirm?: string }) =>
      api.sandboxDecision(repo, ticket, seq, action, confirm),
    onSuccess: (_r, v) => toast.success(DONE[v.action]),
    onError: (e: Error) => toast.error('Could not send your answer', { description: e.message }),
    onSettled: () => {
      if (workflow) void qc.invalidateQueries({ queryKey: qk.workflowBoard(repo, workflow) })
      void qc.invalidateQueries({ queryKey: qk.runsAll(repo) })
      void qc.invalidateQueries({ queryKey: ['repo', repo, 'run'] })
    },
  })
}

/** The failed checks and the log tail, then the actions that fit the hold. */
export function SandboxHoldPanel({
  ticket, seq, hold, workflow, testPrefix, compact = false,
}: {
  ticket: string
  seq: number
  hold: HoldView
  workflow: string | null | undefined
  testPrefix: string
  compact?: boolean
}) {
  const repo = useRepoId()
  const decide = useSandboxDecision(workflow)
  const [typing, setTyping] = useState<SandboxDecisionAction | null>(null)
  const [stopping, setStopping] = useState(false)
  const canFix = hold.hold === 'smoke_failed' || hold.hold === 'crash'
  const send = (action: SandboxDecisionAction, confirm?: string) => {
    // The sheet stays open until the answer is saved; a failure keeps it open and shows the error.
    decide.mutate({ ticket, seq, action, confirm }, { onSuccess: () => { setTyping(null); setStopping(false) } })
  }
  const anyway: SandboxDecisionAction = hold.hold === 'smoke_failed' ? 'deploy_anyway' : 'deploy_without_sandbox'
  const btn = 'h-8 w-fit max-md:h-11'
  return (
    <div data-testid={`${testPrefix}-sandbox-hold`} data-hold={hold.hold} className="flex flex-col gap-2 text-xs">
      {!compact && <p className="break-words font-medium text-status-warn-text" data-testid={`${testPrefix}-sandbox-title`}>{holdTitle(hold)}</p>}
      {hold.reason && <p className="break-words text-foreground/80" data-testid={`${testPrefix}-sandbox-reason`}>{hold.reason}</p>}
      {!compact && hold.checks && hold.checks.length > 0 && (
        <ul className="list-disc space-y-0.5 pl-5 text-foreground/80" data-testid={`${testPrefix}-sandbox-checks`}>
          {hold.checks.map((c) => <li key={c} className="break-words">{c}</li>)}
        </ul>
      )}
      {!compact && hold.log_tail && (
        <pre tabIndex={0} role="region" aria-label="Sandbox log tail" className="max-h-48 overflow-auto rounded-md bg-muted p-2 font-mono text-[11px] whitespace-pre-wrap" data-testid={`${testPrefix}-sandbox-log`}>{hold.log_tail}</pre>
      )}
      <div className="flex flex-wrap gap-2">
        {hold.hold !== 'smoke_failed' && (
          <>
            <Link
              to={`${repoPath(repo, '/settings')}#sandboxes`}
              data-testid={`${testPrefix}-sandbox-repair`}
              className={cn(buttonVariants({ variant: 'outline', size: 'sm' }), btn)}
            >
              <WrenchIcon /> Repair with the wizard
            </Link>
            <Button size="sm" variant="outline" className={btn} data-testid={`${testPrefix}-sandbox-retry`} disabled={decide.isPending} onClick={() => send('retry')}>
              <RotateCcwIcon /> Retry
            </Button>
          </>
        )}
        {canFix && (
          <Button size="sm" className={btn} data-testid={`${testPrefix}-sandbox-fix`} disabled={decide.isPending} onClick={() => send('fix')}>
            <WrenchIcon /> Fix run
          </Button>
        )}
        <Button size="sm" variant="outline" className={btn} data-testid={`${testPrefix}-sandbox-deploy`} disabled={decide.isPending} onClick={() => { decide.reset(); setTyping(anyway) }}>
          <RocketIcon /> {hold.hold === 'smoke_failed' ? 'Deploy anyway' : 'Deploy without the sandbox'}
        </Button>
        <Button size="sm" variant="outline" className={btn} data-testid={`${testPrefix}-sandbox-stop`} disabled={decide.isPending} onClick={() => { decide.reset(); setStopping(true) }}>
          <SquareIcon /> Stop
        </Button>
      </div>
      <ConfirmSheet
        open={stopping}
        testId={`${testPrefix}-sandbox-stop-confirm`}
        title="Stop and mark the task failed?"
        confirmLabel="Stop the task"
        confirmTestId={`${testPrefix}-sandbox-stop-yes`}
        tone="destructive"
        pending={decide.isPending}
        onConfirm={() => send('stop')}
        onCancel={() => { decide.reset(); setStopping(false) }}
      >
        {decide.isError && <p role="alert" className="text-sm text-status-fail-text">{decide.error.message}</p>}
      </ConfirmSheet>
      {typing && (
        <TypedYesConfirm
          open
          testId={`${testPrefix}-sandbox-confirm`}
          title="Deploy without a passed sandbox?"
          description={typing === 'deploy_anyway'
            ? 'This deploys a commit whose sandbox smoke test failed. Type “yes” to go on.'
            : 'The sandbox never ran for this commit, so it is not tested. Type “yes” to go on.'}
          inputTestId={`${testPrefix}-sandbox-yes`}
          inputLabel="Type yes to deploy"
          confirmTestId={`${testPrefix}-sandbox-yes-go`}
          confirmLabel="Deploy"
          pendingLabel="Deploying…"
          tone="destructive"
          pending={decide.isPending}
          error={decide.isError ? decide.error.message : null}
          onConfirm={() => send(typing, 'yes')}
          onCancel={() => { decide.reset(); setTyping(null) }}
        />
      )}
    </div>
  )
}
