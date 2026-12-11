// The Prod verify facts of a `verify` run (docs/prod.md): commit, release, prod link and, in Ask mode, Approve deploy.
import { Hint } from '@/components/hint'
import { ExternalLinkIcon, RocketIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { recoveryText, useApproveDeploy, useCancelDeploy, VerifyActionButtons } from '@/features/board/prodVerify'
import { SandboxHoldPanel } from '@/features/board/SandboxHold'
import type { RunRecord } from '@/lib/api/types'

export function RunVerify({ record }: { record: RunRecord }) {
  const approve = useApproveDeploy(record.workflow_id)
  const cancel = useCancelDeploy(record.workflow_id)
  const v = record.verify
  if (record.kind !== 'verify' || !v) return null
  const awaiting = record.status === 'waiting' && v.awaiting_approval
  return (
    <section
      aria-label="Prod verify"
      data-testid="run-verify"
      className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg border border-node-prod/30 bg-node-prod/8 px-3 py-2.5 text-sm"
    >
      <span className="inline-flex items-center gap-1.5 font-medium text-foreground">
        <RocketIcon className="size-4" aria-hidden /> Prod verify
      </span>
      <Hint text={v.sha}><span className="font-mono text-xs text-muted-foreground" data-testid="run-verify-sha">{v.sha.slice(0, 7)}</span></Hint>
      {v.release && <span className="font-mono text-xs" data-testid="run-verify-release">release {v.release}</span>}
      {v.url && (
        <a
          href={v.url}
          target="_blank"
          rel="noreferrer noopener"
          data-testid="run-verify-url"
          className="inline-flex items-center gap-1 text-brand underline-offset-2 hover:underline max-md:py-1.5"
        >
          Open prod <ExternalLinkIcon className="size-3.5" aria-hidden />
        </a>
      )}
      {recoveryText(v) && <span className="break-words text-foreground/80" data-testid="run-verify-recovery">{recoveryText(v)}</span>}
      <VerifyActionButtons
        ticket={record.ticket} seq={record.seq} status={record.status} toggle={v.toggle} recovery={v.recovery}
        workflow={record.workflow_id} testPrefix="run"
      />
      {record.status === 'waiting' && v.sandbox?.hold && (
        <div className="basis-full">
          <SandboxHoldPanel
            ticket={record.ticket} seq={record.seq} workflow={record.workflow_id} testPrefix="run"
            hold={{ name: v.sandbox.name, hold: v.sandbox.hold, reason: v.sandbox.reason, checks: v.sandbox.checks, log_tail: v.sandbox.log_tail }}
          />
        </div>
      )}
      {v.sandbox && !v.sandbox.hold && (
        <span className="text-xs text-muted-foreground" data-testid="run-verify-sandbox">
          Sandbox {v.sandbox.name}: {v.sandbox.without_sandbox ? 'skipped (deployed without a passed sandbox)' : v.sandbox.passed_sha ? 'smoke tests passed' : 'in progress'}
        </span>
      )}
      {awaiting && (
        <>
          <span className="text-muted-foreground" data-testid="run-verify-awaiting">Ask mode: nothing is deployed until you approve.</span>
          <Button
            size="sm"
            data-testid="run-approve-deploy"
            disabled={approve.isPending}
            onClick={() => approve.mutate({ ticket: record.ticket, seq: record.seq })}
            className="h-8 max-md:h-11"
          >
            <RocketIcon /> Approve deploy
          </Button>
          <Button
            size="sm"
            variant="outline"
            data-testid="run-cancel-deploy"
            disabled={cancel.isPending}
            onClick={() => {
              if (window.confirm('Cancel this deploy? The merged change will not be deployed or verified.')) cancel.mutate({ ticket: record.ticket, seq: record.seq })
            }}
            className="h-8 max-md:h-11"
          >
            Cancel deploy
          </Button>
        </>
      )}
    </section>
  )
}
