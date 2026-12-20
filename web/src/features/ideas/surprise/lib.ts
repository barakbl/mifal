import { repoPath } from '@/lib/repo'
import type { SurpriseBoard, SurpriseCard, SurpriseEvidence, SurpriseRisk, SurpriseSize, SurpriseState } from '@/lib/api/types'

export const SIZE_LABEL: Record<SurpriseSize, string> = { small: 'Small', medium: 'Medium', bold: 'Bold' }
export const SIZE_CHIP: Record<SurpriseSize, string> = {
  small: 'bg-amber-100 text-amber-900 dark:bg-amber-400/20 dark:text-amber-200',
  medium: 'bg-orange-100 text-orange-900 dark:bg-orange-400/20 dark:text-orange-200',
  bold: 'bg-violet-100 text-violet-900 dark:bg-violet-400/20 dark:text-violet-200',
}
export const RISK_CHIP: Record<SurpriseRisk, string> = {
  low: 'bg-emerald-100 text-emerald-900 dark:bg-emerald-400/20 dark:text-emerald-200',
  medium: 'bg-amber-100 text-amber-900 dark:bg-amber-400/20 dark:text-amber-200',
  high: 'bg-red-100 text-red-900 dark:bg-red-400/20 dark:text-red-200',
}

/** `$0.50` for a round. */
export function roundCost(usd: number): string { return `$${usd.toFixed(2)}` }
/** `~$4` for a board's median run (a decimal under $10, whole dollars above). */
export function runCost(usd: number): string { return `~$${usd < 10 ? Math.round(usd * 10) / 10 : Math.round(usd)}` }

export function boardName(boards: readonly SurpriseBoard[] | undefined, id: string): string {
  return boards?.find((b) => b.id === id)?.name ?? id
}

/** "Idea + run · Development · ~$4"; without a cost history the cost is left out (nothing is invented). */
export function runLabel(card: SurpriseCard, boards: readonly SurpriseBoard[] | undefined): string {
  const parts = ['Idea + run', boardName(boards, card.board)]
  if (card.board_cost_usd != null) parts.push(runCost(card.board_cost_usd))
  return parts.join(' · ')
}

export function resultText(state: SurpriseState, ticket: number): string {
  if (state === 'queued') return `In work → #${ticket} · queued (the board is at its run limit)`
  if (state === 'held') return `In work → #${ticket} · ticket made, the run is not going`
  return `In work → #${ticket} · running`
}

/** Where a piece of evidence opens, or null when it is only text. Every link opens in a new tab so the round stays. */
export function evidenceHref(e: SurpriseEvidence, repo: string, slug: string | null): string | null {
  switch (e.kind) {
    case 'ticket': return slug ? `https://github.com/${slug}/issues/${e.ref}` : null
    case 'run': { const [t, s] = e.ref.split('/'); return t && s ? repoPath(repo, `/runs/${t}/${s}`) : null }
    case 'idea': return repoPath(repo, `/ideas/${e.ref}`)
    case 'note': return `${repoPath(repo, '/knowledge')}?view=map&note=${encodeURIComponent(e.ref)}`
    case 'file': case 'doc': return slug ? `https://github.com/${slug}/blob/HEAD/${e.ref.split('/').map(encodeURIComponent).join('/')}` : null
    default: return null
  }
}
