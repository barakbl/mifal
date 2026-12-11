import { TypedYesConfirm } from '@/components/confirm-sheet'
import { short } from './DeployShared'

/**
 * The "Are you sure?" box of a deploy that was not verified in a sandbox. The deploy starts only after the person has
 * typed "yes": the button stays disabled until then. It opens as a modal (a bottom sheet on a phone) with the input focused.
 */
export function DeployConfirm({ sha, busy, disabled, onConfirm, onCancel }: {
  sha: string
  busy: boolean
  disabled: boolean
  onConfirm: (typed: string) => void
  onCancel: () => void
}) {
  return (
    <TypedYesConfirm
      open
      testId="deploy-sure"
      title="Are you sure?"
      description={`${short(sha)} was not verified in a sandbox. Type “yes” to deploy it to prod anyway.`}
      inputTestId="deploy-sure-input"
      inputLabel="Type yes to confirm the deploy"
      confirmTestId="deploy-confirm"
      confirmLabel={`Deploy ${short(sha)} to prod`}
      pendingLabel="Deploying…"
      tone="destructive"
      pending={busy}
      confirmDisabled={disabled}
      onConfirm={onConfirm}
      onCancel={onCancel}
    />
  )
}
