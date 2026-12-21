import { Link } from 'react-router'
import { CostChip, EvidenceChip } from '@/features/challenger/ChallengeChips'
import { useChallenges } from '@/features/challenger/hooks'
import { repoPath, useRepoId } from '@/lib/repo'

/** The stand-up never names more than this many challenges. */
export const SEAT_MAX = 3

/** The ids the Challenger's report names (`data.challenges`), or null when the entry is not the Challenger's seat. */
export function seatIds(data: Record<string, unknown>): number[] | null {
  const raw = data.challenges
  if (!Array.isArray(raw)) return null
  return raw.filter((n): n is number => typeof n === 'number').slice(0, SEAT_MAX)
}

/**
 * The Challenger's seat in the stand-up (docs/challenger.md, "In the daily"): it speaks last and names at most three
 * challenges the owner can answer in a minute, each with its evidence and cost. An id that no longer exists is dropped.
 */
export function ChallengerSeat({ ids }: { ids: number[] }) {
  const repo = useRepoId()
  const list = useChallenges(repo)
  const named = ids.map((id) => list.data?.find((c) => c.id === id)).filter((c) => c !== undefined)
  return (
    <div className="mt-2 flex flex-col gap-2" data-testid="challenger-seat">
      {named.length > 0 && (
        <ol className="flex list-decimal flex-col gap-2.5 pl-5">
          {named.map((c) => (
            <li key={c.id} data-testid={`seat-challenge-${c.id}`}>
              <Link to={`${repoPath(repo, '/challenger')}?open=${c.id}`} className="font-medium underline-offset-2 hover:underline max-md:inline-flex max-md:min-h-11 max-md:items-center">{c.title}</Link>
              <span className="mt-1 flex flex-wrap items-center gap-1.5">
                <EvidenceChip level={c.evidence_level} count={c.evidence.length} />
                <CostChip amount={c.cost_amount} unit={c.cost_unit} />
              </span>
            </li>
          ))}
        </ol>
      )}
      <p className="text-xs text-muted-foreground" data-testid="seat-nothing-else">Nothing else from me today.</p>
    </div>
  )
}
