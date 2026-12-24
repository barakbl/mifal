// "These changes are about 5 approved screens. Reopen them and apply?" (#1412): the Apply stopped because approved changes are about
// approved screens, which are frozen. Nothing has started and nothing is reopened until this is confirmed; the person approves the
// screens again afterwards.
import { ConfirmSheet } from '@/components/confirm-sheet'
import type { ReopenAsk } from './hooks'

export function ReopenApplyConfirm({ ask, pending, onConfirm, onCancel }: {
  ask: ReopenAsk | null; pending: boolean; onConfirm: () => void; onCancel: () => void
}) {
  const n = ask?.screens.length ?? 0
  return (
    <ConfirmSheet
      open={ask !== null} pending={pending} testId="reopen-apply" confirmTestId="reopen-apply-confirm" cancelTestId="reopen-apply-cancel"
      title={`These changes are about ${n} approved screen${n === 1 ? '' : 's'}. Reopen ${n === 1 ? 'it' : 'them'} and apply?`}
      description={`You approve ${n === 1 ? 'it' : 'them'} again afterwards.`}
      confirmLabel="Reopen and apply" pendingLabel="Applying…" onConfirm={onConfirm} onCancel={onCancel}
    >
      <ul data-testid="reopen-apply-screens" className="max-h-48 list-disc space-y-0.5 overflow-y-auto break-words pl-5 text-sm">
        {ask?.screens.map((s) => <li key={s}>{s}</li>)}
      </ul>
    </ConfirmSheet>
  )
}
