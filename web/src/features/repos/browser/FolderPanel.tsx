import { BanIcon, FolderGit2Icon, FolderIcon, LockIcon, SearchXIcon } from 'lucide-react'
import { Skeleton } from '@/components/ui/skeleton'
import type { FolderVerdict as Verdict, FolderVerdictKind } from '@/lib/api/types'
import { tildify } from '../lib'
import { PROBLEM_COPY } from './copy'
import { FolderVerdict } from './FolderVerdict'
import { ReadyAdd } from './ReadyAdd'
import type { Tail } from './useColumns'

export interface FolderPanelProps {
  tail: Tail
  verdict: Verdict | undefined
  verdictLoading: boolean
  verdictFailed: boolean
  onGo: (p: string) => void
  onNavigate: () => void
  onClose: () => void
  onCreate?: (kind: FolderVerdictKind, path: string) => void
  onClone?: (path: string) => void
  onNewFolder: () => void
}

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

/** The right side of the workspace: which folder is selected and what mifal can do with it. Scrolls on its own. */
export function FolderPanel({ tail, verdict, verdictLoading, verdictFailed, onGo, onNavigate, onClose, onCreate, onClone, onNewFolder }: FolderPanelProps) {
  const refused = tail.kind === 'error' && tail.problem === 'outside_home'
  const name = tail.kind === 'listing' ? (tail.listing.breadcrumbs.at(-1)?.name === '~' || tail.listing.breadcrumbs.length === 1 ? 'Home' : tail.listing.breadcrumbs.at(-1)!.name) : tail.name
  const display = tail.kind === 'listing' ? tail.listing.display : tildify(tail.path)
  const eyebrow = refused ? 'Not allowed' : tail.kind === 'loading' ? 'Reading folder…' : 'Selected folder'
  const heading = refused ? 'Pick a folder under ~' : name

  let body: React.ReactNode = null
  if (tail.kind === 'error') {
    const copy = PROBLEM_COPY[tail.problem]
    const Icon = tail.problem === 'unreadable' ? LockIcon : tail.problem === 'not_found' ? SearchXIcon : BanIcon
    body = (
      <p role="alert" data-testid="panel-problem" className="flex items-start gap-2 rounded-lg border border-status-fail/30 bg-status-fail/8 p-3 text-sm text-status-fail-text">
        <Icon aria-hidden className="mt-0.5 size-4 shrink-0" />
        <span><b>{copy.title}.</b> {copy.body}</span>
      </p>
    )
  } else if (tail.kind === 'loading') {
    body = (
      <div role="status" className="grid grid-cols-1 gap-3 px-2 pt-1" data-testid="panel-loading">
        <span className="sr-only">Reading folder…</span>
        <Skeleton className="h-3.5 w-11/12" /><Skeleton className="h-3.5 w-3/4" /><Skeleton className="h-3.5 w-1/2" />
      </div>
    )
  } else {
    const entries = tail.listing.entries
    const repos = entries.filter((e) => e.is_git).length
    body = (
      <>
        {verdict?.verdict === 'files_no_git' && entries.length > 0 && (
          <p data-testid="panel-summary" className="text-sm leading-relaxed text-muted-foreground">
            {plural(entries.length, 'folder', 'folders')} here, {repos} of them {repos === 1 ? 'repo' : 'repos'}. Pick one on the left, make a new folder, or clone a repo into it.
          </p>
        )}
        <FolderVerdict
          variant="panel"
          name={name}
          verdict={verdict}
          loading={verdictLoading}
          failed={verdictFailed}
          onGo={onGo}
          onChoose={() => {}}
          onNavigate={onNavigate}
          onCreate={onCreate}
          onClone={onClone}
          onNewFolder={onNewFolder}
          readySlot={(v) => <ReadyAdd key={v.path} verdict={v} folderName={name} onClose={onClose} />}
        />
      </>
    )
  }

  const CardIcon = verdict?.is_git && tail.kind === 'listing' ? FolderGit2Icon : FolderIcon
  return (
    <aside aria-label="Folder verdict" data-testid="folder-panel" className="flex h-full w-[440px] max-w-[45vw] shrink-0 flex-col gap-4 overflow-y-auto border-l p-4">
      <div>
        <p className="text-xs tracking-wide text-muted-foreground uppercase">{eyebrow}</p>
        <h2 data-testid="panel-name" className="truncate text-base font-semibold">{heading}</h2>
      </div>
      {!refused && tail.kind !== 'loading' && (
        <div data-testid="panel-card" className="flex items-center gap-3 rounded-lg border bg-card p-3">
          <CardIcon aria-hidden className="size-4 shrink-0 text-brand" />
          <div className="min-w-0">
            <p className="truncate text-[15px] font-semibold">{name}</p>
            <p className="font-mono text-xs break-all text-muted-foreground">{display}</p>
          </div>
        </div>
      )}
      {body}
    </aside>
  )
}
