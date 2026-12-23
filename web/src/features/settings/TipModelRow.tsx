import { TipRow } from './TipRow'
import type { FormValues } from './forms'

const HELP = "Off: as today. On: a ticket whose Planner tip says Opus runs the Coder on Opus (Opus costs 2 times Sonnet per token). Compare: half of those tickets run on Opus and the other half stay on Sonnet (the ticket number decides), so the dashboard can show whether Opus saves rounds. It only raises: a Coder already on Opus stays there, and your own choice for a ticket always wins."

/** "Use the Planner's model tip" (#1350): Off / On / Compare. Per repo (`inheritLabel`) it adds "Inherit (global: X)". */
export function TipModelRow({ values, set, inheritLabel, inheritedValue, otherCompare }: {
  values: FormValues
  set: (k: string, v: string) => void
  inheritLabel?: string
  inheritedValue?: string
  /** the effort tip is on Compare in force: one comparison at a time */
  otherCompare?: boolean
}) {
  return (
    <TipRow
      field="tip_model" label="Use the Planner's model tip" resetLabel="the model tip" help={HELP}
      testId="row-tip-model" selectTestId="settings-tip-model"
      values={values} set={set} inheritLabel={inheritLabel} inheritedValue={inheritedValue} otherCompare={otherCompare}
    />
  )
}
