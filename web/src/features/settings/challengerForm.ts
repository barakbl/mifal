// The Challenger's part of the global settings form (docs/challenger.md "Settings and toggle"), under `ch_*` keys.
// The on/off switch is not here: it is the feature toggle `mifal-1204-challenger`, saved on its own.
import { EFFORTS, type ChallengerSettings, type Effort } from '@/lib/api/types'
import { OPUS } from '@/lib/models'

type Values = Record<string, string | undefined>

export const CHALLENGER_TOGGLE = 'mifal-1204-challenger'
/** The server's defaults (schemas/settings.py), for a server that does not send `challenger` yet. */
export const CHALLENGER_FALLBACK: ChallengerSettings = {
  weekly_cap_usd: 25, look_max_usd: 1, model: OPUS, effort: 'high', own_actions_per_week: 5, owner_cards_open_max: 3,
}
const MODEL_RE = /^[A-Za-z0-9][A-Za-z0-9._:[\]/-]{0,99}$/

export function toChallengerForm(c: ChallengerSettings = CHALLENGER_FALLBACK): Record<string, string> {
  return {
    ch_cap: String(c.weekly_cap_usd),
    ch_look_max: String(c.look_max_usd),
    ch_model: c.model,
    ch_effort: c.effort,
    ch_own: String(c.own_actions_per_week),
    ch_cards: String(c.owner_cards_open_max),
  }
}

const money = (s: string | undefined): number | null => {
  const t = (s ?? '').trim()
  if (!/^\d+(\.\d{1,2})?$/.test(t)) return null
  return Number(t)
}
const count = (s: string | undefined): number | null => (/^\d+$/.test((s ?? '').trim()) ? Number(s!.trim()) : null)

export function validateChallenger(v: Values): Record<string, string | undefined> {
  const e: Record<string, string | undefined> = {}
  const cap = money(v.ch_cap)
  const look = money(v.ch_look_max)
  if (cap == null || cap > 100000) e.ch_cap = 'An amount in dollars, 0 or more, such as 25.'
  if (look == null || look > 100000) e.ch_look_max = 'An amount in dollars, 0 or more, such as 1.'
  else if (cap != null && look > cap) e.ch_look_max = 'error: a look may cost more than the weekly cap. next: set the look maximum to the cap or less'
  if (!MODEL_RE.test((v.ch_model ?? '').trim())) e.ch_model = 'Pick a model.'
  const own = count(v.ch_own)
  if (own == null || own > 1000) e.ch_own = 'A whole number from 0 to 1000.'
  const cards = count(v.ch_cards)
  if (cards == null || cards > 100) e.ch_cards = 'A whole number from 0 to 100.'
  return e
}

export function challengerFromForm(v: Values, saved: ChallengerSettings | undefined): ChallengerSettings {
  const base = saved ?? CHALLENGER_FALLBACK
  return {
    ...base,
    weekly_cap_usd: money(v.ch_cap) ?? base.weekly_cap_usd,
    look_max_usd: money(v.ch_look_max) ?? base.look_max_usd,
    model: (v.ch_model ?? '').trim() || base.model,
    effort: (EFFORTS as readonly string[]).includes(v.ch_effort ?? '') ? (v.ch_effort as Effort) : base.effort,
    own_actions_per_week: count(v.ch_own) ?? base.own_actions_per_week,
    owner_cards_open_max: count(v.ch_cards) ?? base.owner_cards_open_max,
  }
}
