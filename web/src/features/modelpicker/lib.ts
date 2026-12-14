import type { Effort, ModelFamily } from '@/lib/api/types'

export interface Stop { value: string; label: string }

const MODEL_NAME: Record<ModelFamily, string> = { sonnet: 'Sonnet', opus: 'Opus' }
const EFFORT_NAME: Record<Effort, string> = { low: 'Low', medium: 'Medium', high: 'High', xhigh: 'X-high', max: 'Max' }

/** "claude-sonnet-5-5" or "sonnet" -> "Sonnet"; anything else as it is. */
export function modelName(model: string | null | undefined): string {
  const m = (model ?? '').toLowerCase()
  if (m.includes('opus')) return MODEL_NAME.opus
  if (m.includes('sonnet')) return MODEL_NAME.sonnet
  return model ?? ''
}

export function effortName(effort: string | null | undefined): string {
  return effort ? (EFFORT_NAME[effort as Effort] ?? effort) : ''
}

/** "Opus · high": the chip text and the confirm dialog's from/to. */
export function settingText(model: string | null | undefined, effort: string | null | undefined): string {
  return [modelName(model), effort ?? ''].filter(Boolean).join(' · ')
}

/** Model, from simple to smart (#832). `default` = no ticket override. */
export function modelStops(defaultModel: string): Stop[] {
  return [
    { value: 'default', label: `Default (${modelName(defaultModel)})` },
    { value: 'sonnet', label: 'Sonnet' },
    { value: 'opus', label: 'Opus' },
  ]
}

/** Effort, from small to high (`Effort` in schemas/common.py). */
export function effortStops(defaultEffort: string | null): Stop[] {
  return [
    { value: 'default', label: defaultEffort ? `Default (${effortName(defaultEffort)})` : 'Default' },
    ...(['low', 'medium', 'high', 'xhigh', 'max'] as const).map((e) => ({ value: e as string, label: EFFORT_NAME[e] })),
  ]
}

export const toModel = (v: string): ModelFamily | null => (v === 'sonnet' || v === 'opus' ? v : null)
export const toEffort = (v: string): Effort | null => (v === 'default' ? null : (v as Effort))

export const APPLIES_NEXT = 'Applies from the next Coder step: the step running now finishes on its model.'
