import type { DashPlannerComparison } from '@/lib/api/types'
import { formatCost } from '@/lib/format-run'

/** The line under the cards: does the lower rework pay for the more expensive plan. */
export function plannerVerdict(c: DashPlannerComparison): string {
  if (c.difference === 'not_enough' || c.extra_plan_cost_usd == null || c.rework_saved_usd == null) {
    return 'Not enough runs yet to say whether the stronger Planner pays for itself (20 runs in each group).'
  }
  const extra = c.extra_plan_cost_usd
  const saved = c.rework_saved_usd
  const cost = extra >= 0 ? `costs ${formatCost(extra)} more per ticket` : `costs ${formatCost(-extra)} less per ticket`
  const rework = saved >= 0 ? `saves ${formatCost(saved)} of rework` : `adds ${formatCost(-saved)} of rework`
  const points = c.difference_points ?? 0
  const share = `The one-round share is ${Math.abs(points)} points ${points >= 0 ? 'higher' : 'lower'} with it: ${c.difference === 'more_than_chance' ? 'more than chance' : 'could be chance'}.`
  return `The stronger Planner ${cost} and ${rework}. ${share}`
}
