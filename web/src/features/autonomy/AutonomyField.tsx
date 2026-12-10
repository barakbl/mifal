import type { Autonomy } from '@/lib/api/types'
import { DEFAULT_AUTONOMY } from './lib'
import { AutonomyPicker } from './AutonomyPicker'
import { useBoardAutonomy } from './hooks'

/**
 * The level of a new or triaged ticket: Haiku's suggestion (with its reason) when there is one, otherwise the chosen
 * board's default. `value` null = not chosen by anyone yet: the picker shows the board default and nothing is sent.
 */
export function AutonomyField({ board, value, onChange, suggested = null, reason = '', testIdPrefix = 'autonomy' }: {
  board: string | null
  value: Autonomy | null
  onChange: (level: Autonomy) => void
  suggested?: Autonomy | null
  reason?: string
  testIdPrefix?: string
}) {
  const fallback = useBoardAutonomy(board)
  const shown = value ?? fallback.data?.level ?? DEFAULT_AUTONOMY
  return (
    <section className="flex flex-col gap-2" aria-labelledby={`${testIdPrefix}-title`} data-testid={`${testIdPrefix}-field`}>
      <h2 id={`${testIdPrefix}-title`} className="text-base font-semibold">How much should the Planner ask you?</h2>
      <AutonomyPicker value={shown} onChange={onChange} suggested={suggested} reason={reason} testIdPrefix={testIdPrefix} />
      {value == null && <p className="text-xs text-muted-foreground" data-testid={`${testIdPrefix}-default-note`}>The board’s default.</p>}
    </section>
  )
}
