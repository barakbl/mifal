import type { TipRuleEffect, TipVerdictKey } from '@/lib/api/types'

export const VERDICT_LABEL: Record<TipVerdictKey, string> = { too_low: 'Too low', too_high: 'Too high', right: 'Right', cant_tell: "Can't tell" }
export const MAX_RULES = 10
const pct = (v: number | null) => (v == null ? '–' : `${Math.round(v * 100)}%`)

/** What a rule did to the share of right tips: said in words, "did not help" included, so the owner can remove it. */
export function effectText(e: TipRuleEffect | undefined): string {
  if (!e || e.status === 'not_enough') return `Not enough runs yet to judge it (${e?.before_runs ?? 0} before, ${e?.after_runs ?? 0} after; 5 on each side are needed).`
  const nums = `right tips: ${pct(e.before_share)} before (${e.before_runs} runs), ${pct(e.after_share)} after (${e.after_runs} runs)`
  return e.status === 'helped' ? `It helped: ${nums}.` : `It did not help: ${nums}. You can remove it.`
}
