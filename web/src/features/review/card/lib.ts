import { effortName, modelName } from '@/features/modelpicker/lib'
import type { AttentionItem, AttentionOption, CoderModelPreset, ModelEstimate } from '@/lib/api/types'

/** The chip of "why it's stuck", by the decision's `cause`; `other` and unknown causes show no chip. */
export const CAUSE_LABEL: Record<string, string> = {
  skill: 'Needs a stronger Coder',
  missing_input: 'Needs something from you',
  not_doable_in_run: "Can't be done in a run",
  environment: 'Environment',
  disagreement: 'Reviewers and Coder disagree',
}

export function causeLabel(cause: string | null | undefined): string | null {
  return cause ? (CAUSE_LABEL[cause] ?? null) : null
}

/** "$0.7", "$3.1"; under 10 cents it keeps two decimals so it does not read "$0.0". */
export function usd(v: number): string {
  return `$${v < 0.1 ? v.toFixed(2) : v.toFixed(1)}`
}

/** "About $0.7 a round now; about $3.1 with Opus, High (from your last 30 Coder steps)". Null when there is no history at all. */
export function estimateLine(e: ModelEstimate, model: string | null, effort: string | null): string | null {
  if (e.from_usd == null || e.to_usd == null) return null
  const to = [modelName(model), effort ? effortName(effort) : ''].filter(Boolean).join(', ')
  const basis = e.basis === 'history' ? `from your last ${Math.max(1, Math.min(e.from_samples, e.to_samples))} Coder steps` : 'rough: price ratio'
  return `About ${usd(e.from_usd)} a round now; about ${usd(e.to_usd)} with ${to} (${basis})`
}

/** The cost or time line of an option that starts work: the forecast of the recommended one, else its first "bad" line. */
export function optionCostLine(option: AttentionOption, item: Pick<AttentionItem, 'forecast'>): string | null {
  if (option.recommended && item.forecast) return item.forecast
  return option.bad?.[0] ?? null
}

/** The item's "send back" option: the card's send-back part opens from it. */
export const sendBackOption = (item: Pick<AttentionItem, 'options'>): AttentionOption | undefined =>
  (item.options ?? []).find((o) => o.action === 'send_back')

export const EFFORTS = ['low', 'medium', 'high', 'xhigh', 'max'] as const

export const presetKey = (p: CoderModelPreset | undefined) => `${p?.preset.model ?? ''}/${p?.preset.effort ?? ''}`
