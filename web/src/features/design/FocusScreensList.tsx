// The studio page's list of screens: every screen × state of the brief, with whether the demo opens it from its link. Each
// opens the focus view (a new tab) on that screen and state.
import { ExpandIcon } from 'lucide-react'
import { Link } from 'react-router'
import { repoPath, useRepoId } from '@/lib/repo'
import type { ShotsStatus } from '@/lib/api/types'
import { focusSearch, isUnreached, type ScreenState } from './pins'

export function FocusScreensList({ number, option, version, screens, unreached, shotsStatus }: {
  number: number; option: string; version: string; screens: ScreenState[]
  unreached?: { screen: string; state: string }[]; shotsStatus?: ShotsStatus
}) {
  const repo = useRepoId()
  if (screens.length === 0) return null
  return (
    <section aria-label="Screens" data-testid="screens-list" className="space-y-2 rounded-xl border bg-card p-3.5">
      <h2 className="text-sm font-semibold">Screens <span className="text-xs font-normal text-muted-foreground tabular-nums">{screens.length}</span></h2>
      <ul className="space-y-1">
        {screens.map((s) => {
          const miss = shotsStatus === 'ok' && isUnreached(unreached, s)
          return (
            <li key={`${s.screen}\u0000${s.state}`} className="flex items-center gap-2 text-sm">
              <span className="min-w-0 flex-1 truncate">{[s.screen, s.state].filter(Boolean).join(' · ')}</span>
              {miss && <span data-testid="screen-unreached" className="shrink-0 text-xs text-status-warn-text">not reached</span>}
              <Link
                to={repoPath(repo, `/design/${number}/view`) + focusSearch({ option, version, screen: s.screen, state: s.state })}
                target="_blank" rel="noopener" aria-label={`Open ${[s.screen, s.state].filter(Boolean).join(' · ')} full screen`}
                className="inline-flex size-9 shrink-0 items-center justify-center rounded-lg text-muted-foreground hover:bg-muted max-md:size-11"
              >
                <ExpandIcon className="size-4" aria-hidden />
              </Link>
            </li>
          )
        })}
      </ul>
    </section>
  )
}
