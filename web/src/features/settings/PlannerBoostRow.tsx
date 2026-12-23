import { TipRow } from './TipRow'
import type { FormValues } from './forms'

const HELP = "Off: as today. On: the Planner of every ticket runs on Opus at high effort. Compare: half of the tickets do and the others stay as they are (the ticket number decides), so the dashboard can show whether a stronger plan saves rework. It costs about twice as much per plan (Opus costs 2 times Sonnet per token), and on a subscription it uses the same usage limit as everything else. It only raises: a Planner already on Opus, or at high effort or more, is not lowered. It covers the Planner of a normal run and its re-plans, not the research planner, the Design Studio, the explorer or the chats. Compare can run beside a Coder comparison: it splits the tickets differently."

/** "Stronger Planner" (#1382): Off / On / Compare. Per repo (`inheritLabel`) it adds "Inherit (global: X)". It never conflicts with the Coder's tips. */
export function PlannerBoostRow({ values, set, inheritLabel, inheritedValue }: {
  values: FormValues
  set: (k: string, v: string) => void
  inheritLabel?: string
  inheritedValue?: string
}) {
  return (
    <TipRow
      field="planner_boost" label="Stronger Planner" resetLabel="the stronger Planner" help={HELP}
      testId="row-planner-boost" selectTestId="settings-planner-boost"
      values={values} set={set} inheritLabel={inheritLabel} inheritedValue={inheritedValue}
    />
  )
}
