// The sandbox hold of a verify run (docs/sandbox.md): prod is not deployed, and you decide. Shown on the board card and
// on the run page. Deploying without a passed sandbox needs a typed "yes", as on the Deploy screen.
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { RocketIcon, RotateCcwIcon, SquareIcon, WrenchIcon } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { Button, buttonVariants } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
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
  const [yes, setYes] = useState('')
  const [stopping, setStopping] = useState(false)
  const canFix = hold.hold === 'smoke_failed' || hold.hold === 'crash'
  const send = (action: SandboxDecisionAction, confirm?: string) => {
    decide.mutate({ ticket, seq, action, confirm })
    setTyping(null)
    setYes('')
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
        <pre className="max-h-48 overflow-auto rounded-md bg-muted p-2 font-mono text-[11px] whitespace-pre-wrap" data-testid={`${testPrefix}-sandbox-log`}>{hold.log_tail}</pre>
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
        <Button size="sm" variant="outline" className={btn} data-testid={`${testPrefix}-sandbox-deploy`} disabled={decide.isPending} onClick={() => setTyping(anyway)}>
          <RocketIcon /> {hold.hold === 'smoke_failed' ? 'Deploy anyway' : 'Deploy without the sandbox'}
        </Button>
        <Button size="sm" variant="outline" className={btn} data-testid={`${testPrefix}-sandbox-stop`} disabled={decide.isPending} onClick={() => setStopping(true)}>
          <SquareIcon /> Stop
        </Button>
      </div>
      {stopping && (
        <div className="flex flex-wrap items-center gap-2" role="group" data-testid={`${testPrefix}-sandbox-stop-confirm`}>
          <span>Stop and mark the task failed?</span>
          <Button size="sm" variant="destructive" className={btn} data-testid={`${testPrefix}-sandbox-stop-yes`} disabled={decide.isPending} onClick={() => { setStopping(false); send('stop') }}>
            Stop the task
          </Button>
          <Button size="sm" variant="outline" className={btn} onClick={() => setStopping(false)}>Cancel</Button>
        </div>
      )}
      {typing && (
        <form
          className="flex flex-wrap items-center gap-2"
          data-testid={`${testPrefix}-sandbox-confirm`}
          onSubmit={(e) => { e.preventDefault(); if (yes.trim().toLowerCase() === 'yes') send(typing, 'yes') }}
        >
          <label className="flex flex-col gap-1">
            <span>This deploys a commit that has not passed the sandbox. Type “yes” to go on.</span>
            <Input value={yes} onChange={(e) => setYes(e.target.value)} aria-label="Type yes to deploy" data-testid={`${testPrefix}-sandbox-yes`} className="h-9 max-w-40 max-md:h-11" autoComplete="off" />
          </label>
          <Button type="submit" size="sm" data-testid={`${testPrefix}-sandbox-yes-go`} disabled={yes.trim().toLowerCase() !== 'yes' || decide.isPending} className={btn}>
            Deploy
          </Button>
        </form>
      )}
    </div>
  )
}
