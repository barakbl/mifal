import { KINDS } from '@/features/inbox/lib'
import type { AttentionItem, AttentionKind } from '@/lib/api/types'

/** The kinds that raise a browser notification (brain, production and setup items are slow and stay in the inbox). */
export const NOTIFY_KINDS: AttentionKind[] = ['question', 'environment', 'merge_failed', 'run_failed', 'needs_review', 'manager']

/** [singular, plural] as used in a sentence: "1 merge failed · 2 need review". */
const PHRASE: Record<AttentionKind, [string, string]> = {
  question: ['question', 'questions'],
  environment: ['environment problem', 'environment problems'],
  merge_failed: ['merge failed', 'merges failed'],
  run_failed: ['run failed', 'runs failed'],
  needs_review: ['needs review', 'need review'],
  brain: ['brain change', 'brain changes'],
  prod: ['deploy problem', 'deploy problems'],
  setup: ['setup', 'setup'],
  base_red: ['red main', 'red main'],
  usage_limit: ['usage limit', 'usage limits'],
  agents_killed: ['agents stopped from outside', 'agents stopped from outside'],
  manager: ['suggestion', 'suggestions'],
  brain_recurring: ['fact to fix at its source', 'facts to fix at their source'],
  stub: ['orphaned stub', 'orphaned stubs'],
  web_access: ['web access request', 'web access requests'],
  umbrella_stuck: ['stuck umbrella', 'stuck umbrellas'],
  umbrella_turn: ['umbrella for you', 'umbrellas for you'],
  author_ok: ['ticket waiting for your OK', 'tickets waiting for your OK'],
  design_check: ['missing design check', 'missing design checks'],
  challenge: ['challenge', 'challenges'],
  challenger_action: ['Challenger action', 'Challenger actions'],
  tip_compare: ['effort comparison to look at', 'effort comparisons to look at'],
  more_time: ['step that needs more time', 'steps that need more time'],
  lab: ['experiment', 'experiments'],
  net_result: ['safety net result', 'safety net results'],
}

/** "1 merge failed · 2 need review": the kinds behind a count, in the inbox order. */
export function describeKinds(items: Pick<AttentionItem, 'kind'>[]): string {
  const n: Partial<Record<AttentionKind, number>> = {}
  for (const i of items) n[i.kind] = (n[i.kind] ?? 0) + 1
  return KINDS.filter((k) => n[k]).map((k) => `${n[k]} ${PHRASE[k][n[k] === 1 ? 0 : 1]}`).join(' · ')
}
