import { RocketIcon, TriangleAlertIcon } from 'lucide-react'
import { useId, useState } from 'react'
import { Button } from '@/components/ui/button'
import { short } from './DeployShared'

/** "yes", in any case: the same rule the server applies (it trims too) */
const isYes = (text: string) => text.trim().toLowerCase() === 'yes'

/**
 * The "Are you sure?" box of a deploy that was not verified in a sandbox. The deploy starts only after the person has
 * typed "yes": the button stays disabled until then.
 */
export function DeployConfirm({ sha, busy, disabled, onConfirm, onCancel }: {
  sha: string
  busy: boolean
  disabled: boolean
  onConfirm: (typed: string) => void
  onCancel: () => void
}) {
  const [typed, setTyped] = useState('')
  const id = useId()
  return (
    <div role="alertdialog" aria-labelledby={`${id}-t`} data-testid="deploy-sure" className="space-y-2 rounded-xl border border-status-warn/30 bg-status-warn/10 p-3">
      <p id={`${id}-t`} className="flex items-start gap-2 text-sm font-medium text-status-warn-text">
        <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden />
        Are you sure? {short(sha)} was not verified in a sandbox. Type “yes” to deploy it to prod anyway.
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <input
          data-testid="deploy-sure-input"
          aria-label="Type yes to confirm the deploy"
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          placeholder="yes"
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && isYes(typed) && !busy && !disabled) onConfirm(typed) }}
          className="h-9 w-32 rounded-lg border bg-background px-3 text-sm max-md:min-h-11"
        />
        <Button type="button" data-testid="deploy-confirm" disabled={!isYes(typed) || busy || disabled} onClick={() => onConfirm(typed)} className="max-md:min-h-11">
          <RocketIcon className="size-4" aria-hidden />Deploy {short(sha)} to prod
        </Button>
        <Button type="button" variant="ghost" onClick={onCancel} className="max-md:min-h-11">Cancel</Button>
      </div>
    </div>
  )
}
