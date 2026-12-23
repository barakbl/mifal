import { TipRow } from './TipRow'
import type { FormValues } from './forms'

const HELP = 'Off: as today. On: the Coder runs at high effort on a ticket the Planner calls hard (tip opus, or effort high, xhigh or max). Compare: half of the hard tickets run at high and the other half stay as they are (the ticket number decides), so the dashboard can show whether high helps. Only the effort changes, never the model, and your own choice for a ticket always wins.'

/** "Use the Planner's effort tip" (#1308): Off / On / Compare. Per repo (`inheritLabel`) it adds "Inherit (global: X)". */
export function TipEffortRow({ values, set, inheritLabel, inheritedValue, otherCompare }: {
  values: FormValues
  set: (k: string, v: string) => void
  inheritLabel?: string
  inheritedValue?: string
  /** the model tip is on Compare in force (#1350): one comparison at a time */
  otherCompare?: boolean
}) {
  return (
    <TipRow
      field="tip_effort" label="Use the Planner's effort tip" resetLabel="the effort tip" help={HELP}
      testId="row-tip-effort" selectTestId="settings-tip-effort"
      values={values} set={set} inheritLabel={inheritLabel} inheritedValue={inheritedValue} otherCompare={otherCompare}
    />
  )
}
