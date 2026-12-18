import { CheckIcon, ChevronRightIcon, CopyIcon, DownloadIcon, FolderGit2Icon, FolderPlusIcon, GitBranchIcon, ShieldIcon, SparklesIcon } from 'lucide-react'
import { GithubMark } from '../GithubMark'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import type { FolderVerdict as Verdict, FolderVerdictKind } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { CREATE_OFFERS, shellPath } from './copy'

/** A command to copy. It wraps at spaces (never inside a word) and is selectable in one tap. */
export function CliCommand({ command, labelled }: { command: string; labelled?: boolean }) {
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(command)
      toast.success('Copied')
    } catch {
      toast.error('Couldn’t copy. Select the command and copy it by hand.')
    }
  }
  return (
    <div className="flex items-start gap-2 rounded-lg border bg-muted/40 p-2" data-testid="cli-command">
      <div className="min-w-0 flex-1">
        {labelled && <span className="block text-xs text-muted-foreground">CLI</span>}
        <code
          data-testid="cli-command-text"
          className="block select-all whitespace-normal break-normal font-mono text-xs leading-relaxed [overflow-wrap:break-word]"
        >
          {command}
        </code>
      </div>
      <Button type="button" variant="ghost" size="icon" aria-label="Copy command" onClick={copy} className="size-9 shrink-0 pointer-coarse:size-11">
        <CopyIcon aria-hidden />
      </Button>
    </div>
  )
}

function Offer({ icon: Icon, title, testId, primary, children }: {
  icon: React.ComponentType<{ className?: string }>
  title: string
  testId: string
  /** the offer to take (panel only): outlined in the brand colour */
  primary?: boolean
  children: React.ReactNode
}) {
  return (
    <section data-testid={testId} className={cn('grid grid-cols-1 gap-2 rounded-lg border bg-card p-3', primary && 'border-brand ring-1 ring-brand')}>
      <h3 className="flex items-center gap-2 text-sm font-semibold">
        <Icon className="size-4 shrink-0 text-brand" />
        <span className="min-w-0">{title}</span>
      </h3>
      {children}
    </section>
  )
}

const text = 'text-sm leading-relaxed text-muted-foreground'

export interface FolderVerdictProps {
  /** the folder's name, for headings */
  name: string
  verdict: Verdict | undefined
  loading: boolean
  failed: boolean
  /** why nothing can be chosen here (refused/unreadable listing), shown as the reason next to the disabled button */
  blocked?: string
  onGo: (path: string) => void
  onChoose: (display: string) => void
  /** a link inside was followed (closes the dialog) */
  onNavigate: () => void
  /** the create/clone flows; without them the offers are text only */
  onCreate?: (kind: FolderVerdictKind, path: string) => void
  onClone?: (path: string) => void
  /** `sheet` (default): phone sheet with its own header. `panel`: the desktop workspace's right panel, which has its own header. */
  variant?: 'sheet' | 'panel'
  /** panel: what the "Ready to add" offer holds in place of the Add button (name field, Add button) */
  readySlot?: (v: Verdict) => React.ReactNode
  /** panel: opens the New folder row in the last column */
  onNewFolder?: () => void
}

/** What mifal can do with the folder being looked at. A side panel on desktop, a sheet at the bottom on phones. */
export function FolderVerdict({ name, verdict, loading, failed, blocked, onGo, onChoose, onNavigate, onCreate, onClone, variant = 'sheet', readySlot, onNewFolder }: FolderVerdictProps) {
  const panel = variant === 'panel'
  let body: React.ReactNode
  if (blocked) {
    body = (
      <>
        <Button type="button" disabled data-testid="choose-disabled" aria-describedby="choose-reason" className="max-md:h-11">Choose this folder</Button>
        <p id="choose-reason" data-testid="choose-reason" className={text}>{blocked}</p>
      </>
    )
  } else if (loading || (!verdict && !failed)) {
    body = (
      <div role="status" className="grid grid-cols-1 gap-2" data-testid="verdict-loading">
        <span className="sr-only">Reading folder…</span>
        <Skeleton className="h-4 w-3/4" /><Skeleton className="h-4 w-1/2" /><Skeleton className="h-9 w-full" />
      </div>
    )
  } else if (failed || !verdict) {
    body = <p role="alert" data-testid="verdict-failed" className={text}>Couldn’t check this folder. Open it again, or pick another one.</p>
  } else {
    const v = verdict
    const offer = CREATE_OFFERS[v.verdict]
    body = (
      <>
        {v.verdict === 'ready' && (
          <Offer icon={CheckIcon} title="Ready to add" testId="offer-add" primary={panel}>
            <p className={text}>
              Git repo{v.github && <> with GitHub remote <span className="font-mono text-[13px] [overflow-wrap:anywhere]">{v.github}</span></>}.
            </p>
            {panel && readySlot ? readySlot(v) : (
              <Button type="button" data-testid="choose-folder" onClick={() => onChoose(v.display)} className="max-md:h-11">
                Add {name}
              </Button>
            )}
            <CliCommand command={`mifal repo add ${shellPath(v.display)}`} labelled={panel} />
          </Offer>
        )}
        {offer && (
          <Offer icon={v.verdict === 'files_no_git' ? ShieldIcon : SparklesIcon} title={offer.title} testId={`offer-${v.verdict}`} primary={panel}>
            <p className={text}>{offer.body}</p>
            {onCreate && (
              <Button type="button" data-testid="create-btn" onClick={() => onCreate(v.verdict, v.path)} className="max-md:h-11">
                {offer.cta}<ChevronRightIcon aria-hidden />
              </Button>
            )}
            <CliCommand command={`mifal repo add --create ${shellPath(v.display)}`} labelled={panel} />
          </Offer>
        )}
        {v.verdict === 'inside_repo' && v.top && (
          <Offer icon={GitBranchIcon} title={`Inside ${v.top.display.split('/').pop() || v.top.display}`} testId="offer-top" primary={panel}>
            <p className={text}>
              {name} is a folder of the repo at <span className="font-mono text-[13px] [overflow-wrap:anywhere]">{v.top.display}</span>. mifal adds whole repos, from their top folder.
            </p>
            <Button type="button" data-testid="go-top" onClick={() => onGo(v.top!.path)} className="max-md:h-11">
              Go to {v.top.display.split('/').pop() || v.top.display}<ChevronRightIcon aria-hidden />
            </Button>
            {v.repo_id && (
              <p className="text-xs text-muted-foreground">
                Already added as <Link to={repoPath(v.repo_id)} onClick={onNavigate} className="font-medium underline underline-offset-2 touch-target-inline">{v.repo_id}</Link>.
              </p>
            )}
          </Offer>
        )}
        {v.verdict === 'added' && v.repo_id && (
          <Offer icon={CheckIcon} title={`Already added as ‘${v.repo_name ?? v.repo_id}’`} testId="offer-added" primary={panel}>
            <p className={text}>{v.github ?? v.repo_name ?? name} is in mifal.</p>
            <Button
              render={<Link to={repoPath(v.repo_id)} onClick={onNavigate} data-testid="open-repo" />}
              nativeButton={false}
              className="max-md:h-11"
            >
              Open {v.repo_id}<ChevronRightIcon aria-hidden />
            </Button>
          </Offer>
        )}
        {onClone && !panel && (v.verdict === 'empty' || v.verdict === 'files_no_git') && (
          <Button type="button" variant="link" data-testid="clone-btn" onClick={() => onClone(v.path)} className="justify-start px-0 max-md:h-11">
            Clone from GitHub instead
          </Button>
        )}
        {panel && onClone && v.verdict === 'files_no_git' && (
          <Offer icon={GithubMark} title="Clone from GitHub" testId="offer-clone">
            <p className={text}>Pick one of your repos or your orgs’ repos, or paste a URL. It is cloned into {v.display} or a new folder in it, then added.</p>
            <Button type="button" data-testid="clone-btn" onClick={() => onClone(v.path)}>
              <DownloadIcon aria-hidden />Clone into {name}…
            </Button>
            {onNewFolder && <div className="flex items-center gap-3 text-xs text-muted-foreground"><span className="h-px flex-1 bg-border" />or<span className="h-px flex-1 bg-border" /></div>}
            {onNewFolder && <Button type="button" variant="outline" data-testid="panel-new-folder" onClick={onNewFolder}><FolderPlusIcon aria-hidden />New folder in {name}</Button>}
          </Offer>
        )}
        {panel && onClone && v.verdict !== 'files_no_git' && (
          <Button type="button" variant="link" data-testid="clone-btn" onClick={() => onClone(v.path)} className="justify-self-center">
            Clone a different repo instead
          </Button>
        )}
      </>
    )
  }

  return (
    <div data-testid="folder-verdict" className="grid grid-cols-1 content-start gap-3">
      {!panel && <div className="flex min-w-0 items-center gap-2">
        <FolderGit2Icon aria-hidden className="size-4 shrink-0 text-muted-foreground" />
        <h2 className="min-w-0 truncate text-sm font-semibold">{name}</h2>
        <span className="shrink-0 text-xs text-muted-foreground">Selected folder</span>
      </div>}
      {body}
    </div>
  )
}
