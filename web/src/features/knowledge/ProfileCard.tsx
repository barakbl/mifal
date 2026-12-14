import { Hint } from '@/components/hint'
import { useQuery } from '@tanstack/react-query'
import {
  CircleCheckIcon, CircleDashedIcon, CircleMinusIcon, CircleXIcon, CompassIcon, LoaderCircleIcon, RefreshCwIcon,
  TriangleAlertIcon, type LucideIcon,
} from 'lucide-react'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { CopyButton } from '@/features/runs/common'
import { api, qk } from '@/lib/api/client'
import type { CommandStatus, PartCommand, PartSource, RepoProfile, RepoProfileView, VerifiedCommand } from '@/lib/api/types'
import { formatDuration, formatRelative } from '@/lib/format-run'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { useCoverageActions, useExploreActions, useProfile } from './hooks'
import { commandRows, explorePath, profileBadge, sha7, STATUS_LABEL, type CommandRow, type ProfileBadge } from './lib'

const STATUS_ICON: Record<CommandStatus, { icon: LucideIcon; cls: string }> = {
  pass: { icon: CircleCheckIcon, cls: 'text-status-ok-text' },
  fail: { icon: CircleXIcon, cls: 'text-status-fail-text' },
  error: { icon: TriangleAlertIcon, cls: 'text-status-fail-text' },
  skipped: { icon: CircleMinusIcon, cls: 'text-muted-foreground' },
  unverified: { icon: CircleDashedIcon, cls: 'text-muted-foreground' },
}

const BADGE_TONE: Record<ProfileBadge['kind'], string> = {
  verified: 'bg-status-ok/10 text-status-ok-text ring-status-ok/25',
  partial: 'bg-status-warn/12 text-foreground ring-status-warn/35',
  failed: 'bg-status-fail/10 text-status-fail-text ring-status-fail/25',
  unverified: 'bg-muted text-muted-foreground ring-border',
  none: 'bg-muted text-muted-foreground ring-border',
  checking: 'bg-brand/10 text-brand ring-brand/25',
}

export function ProfileStatusBadge({ view, href }: { view: RepoProfileView; href: string | null }) {
  const b = profileBadge(view)
  const cls = cn('inline-flex h-6 items-center gap-1.5 rounded-full px-2.5 text-xs font-medium ring-1 ring-inset', BADGE_TONE[b.kind])
  const inner = (
    <>
      {b.kind === 'checking' && <LoaderCircleIcon className="size-3 animate-spin motion-reduce:animate-none" aria-hidden />}
      {b.label}
    </>
  )
  return b.kind === 'checking' && href ? (
    <Link to={href} data-testid="profile-status" data-kind={b.kind} aria-label="Checking: open the explore run" className={cn(cls, 'outline-none hover:bg-brand/15 focus-visible:ring-3 focus-visible:ring-ring/50')}>{inner}</Link>
  ) : (
    <span data-testid="profile-status" data-kind={b.kind} className={cls}>{inner}</span>
  )
}

function CommandLine({ row }: { row: CommandRow }) {
  const c: VerifiedCommand | null = row.command
  if (!c) {
    return (
      <li data-testid={`cmd-${row.key}`} className="flex items-center gap-3 px-4 py-2.5 sm:px-5">
        <CircleDashedIcon className="size-4 shrink-0 text-muted-foreground/50" aria-hidden />
        <span className="w-20 shrink-0 text-sm font-medium text-muted-foreground">{row.label}</span>
        <span className="text-sm text-muted-foreground">Not detected</span>
      </li>
    )
  }
  const { icon: Icon, cls } = STATUS_ICON[c.status]
  const showTail = (c.status === 'fail' || c.status === 'error') && c.output_tail.trim()
  return (
    <li data-testid={`cmd-${row.key}`} data-status={c.status} className="px-4 py-2.5 sm:px-5">
      <div className="flex items-start gap-3">
        <Icon aria-hidden className={cn('mt-0.5 size-4 shrink-0', cls)} />
        <span className="sr-only">{STATUS_LABEL[c.status]}:</span>
        <div className="grid min-w-0 flex-1 gap-x-3 gap-y-1 sm:grid-cols-[5rem_minmax(0,1fr)_auto] sm:items-center">
          <span className="text-sm font-medium">{row.label}</span>
          <div className="flex min-w-0 items-start gap-1 sm:items-center">
            <Hint text={c.command}><code className="min-w-0 rounded bg-muted px-1.5 py-0.5 font-mono text-[12px] break-words max-sm:whitespace-pre-wrap sm:truncate">{c.command}</code></Hint>
            <CopyButton text={c.command} label={`Copy ${row.label.toLowerCase()} command`} />
          </div>
          <div className="flex flex-wrap items-center gap-x-3 text-xs text-muted-foreground tabular-nums">
            {c.duration_ms != null && <span>{formatDuration(c.duration_ms)}</span>}
            {c.confidence === 'low' && <span className="text-status-warn-text">Low confidence</span>}
            {c.check_path && <Hint text={c.check_path}><span className="min-w-0 break-all font-mono sm:truncate">{c.check_path}</span></Hint>}
          </div>
        </div>
      </div>
      {(c.note || showTail) && (
        <div className="mt-1.5 pl-7">
          {c.note && <p className="text-xs leading-relaxed text-muted-foreground">{c.note}</p>}
          {showTail && (
            <details className="mt-1 text-xs">
              <summary className="cursor-pointer text-muted-foreground outline-none hover:text-foreground focus-visible:text-foreground">Output</summary>
              <pre className="mt-1 max-h-48 max-w-full overflow-auto rounded-md bg-muted px-2.5 py-2 font-mono text-[11.5px] leading-snug">{c.output_tail}</pre>
            </details>
          )}
        </div>
      )}
    </li>
  )
}

function EnvRow({ profile }: { profile: RepoProfile }) {
  const repo = useRepoId()
  const cands = useQuery({ queryKey: qk.envCandidates(repo), queryFn: () => api.listEnvCandidates(repo) })
  if (profile.env.length === 0) return null
  return (
    <div data-testid="profile-env" className="px-4 py-3 sm:px-5">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <h3 className="text-sm font-medium">Environment it needs</h3>
        <Link to={`${repoPath(repo, '/settings')}#env`} className="text-xs text-muted-foreground underline underline-offset-2 hover:text-foreground touch-target-inline">Manage in settings</Link>
      </div>
      <ul className="mt-2 flex flex-wrap gap-1.5" aria-label="Environment variables">
        {profile.env.map((e) => {
          const allowed = cands.data ? cands.data.some((c) => c.name === e.name && c.allowed) : null
          return (
            <li key={e.name}><Hint text={e.purpose || undefined}>
              <Link
                to={`${repoPath(repo, '/settings')}#env`}
                data-testid={`env-${e.name}`}
                data-allowed={allowed ?? undefined}
                className={cn(
                  'inline-flex min-h-6 items-center gap-1.5 rounded-md px-2 font-mono text-[12px] ring-1 ring-inset outline-none transition-colors focus-visible:ring-3 focus-visible:ring-ring/50',
                  allowed ? 'bg-status-ok/8 ring-status-ok/25 hover:bg-status-ok/12' : 'bg-muted ring-border hover:bg-muted/70',
                )}
              >
                {e.name}
                <span className={cn('font-sans text-[11px]', allowed ? 'text-status-ok-text' : 'text-muted-foreground')}>
                  {allowed == null ? '' : allowed ? 'Allowed' : 'Not allowed'}
                </span>
              </Link>
            </Hint></li>
          )
        })}
      </ul>
    </div>
  )
}

const SOURCE_TONE: Record<PartSource, string> = {
  repo: 'bg-status-ok/10 text-status-ok-text ring-status-ok/25',
  baseline: 'bg-brand/10 text-brand ring-brand/25',
  none: 'bg-muted text-muted-foreground ring-border',
}
const SOURCE_HINT: Record<PartSource, string> = {
  repo: 'The repo’s own command',
  baseline: 'A zero-config command mifal adds in the check script',
  none: 'Not checked',
}
const COVERAGE_KINDS = ['lint', 'typecheck', 'test'] as const

/** Part × kind: which command checks each part of the repo, and where it comes from (`repo`, `baseline`, `none`). */
function CoverageTable({ parts }: { parts: PartCommand[] }) {
  const keys = [...new Set(parts.map((r) => `${r.part}\u0000${r.language}`))]
  const cell = (key: string, kind: PartCommand['kind']) => {
    const [part, language] = key.split('\u0000')
    return parts.find((r) => r.part === part && r.language === language && r.kind === kind)
  }
  return (
    <div data-testid="profile-coverage" className="px-4 py-3 sm:px-5">
      <h3 className="text-sm font-medium">What each check covers</h3>
      <div className="mt-2 overflow-x-auto">
        <table className="w-full min-w-[22rem] border-separate border-spacing-y-1 text-left text-sm">
          <thead>
            <tr className="text-xs text-muted-foreground">
              <th scope="col" className="pr-3 font-medium">Part</th>
              {COVERAGE_KINDS.map((k) => <th key={k} scope="col" className="px-1.5 font-medium capitalize">{k}</th>)}
            </tr>
          </thead>
          <tbody>
            {keys.map((key) => {
              const [part, language] = key.split('\u0000')
              return (
                <tr key={key} data-testid={`coverage-${part}-${language}`}>
                  <th scope="row" className="pr-3 font-normal">
                    <span className="font-mono text-[12px]">{part}</span> <span className="text-xs text-muted-foreground">{language}</span>
                  </th>
                  {COVERAGE_KINDS.map((k) => {
                    const c = cell(key, k)
                    const src: PartSource = c?.source ?? 'none'
                    return (
                      <td key={k} className="px-1.5">
                        <Hint text={c?.command || c?.note || SOURCE_HINT[src]}>
                          <span data-testid={`coverage-${part}-${language}-${k}`} data-source={src} className={cn('inline-flex h-5 items-center rounded-full px-2 text-[11px] font-medium ring-1 ring-inset', SOURCE_TONE[src])}>{src}</span>
                        </Hint>
                      </td>
                    )
                  })}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}

/** The coverage notice and the owner-edited check scripts waiting for a decision (the Inbox items link here). */
function CoverageNotes({ profile }: { profile: RepoProfile }) {
  const { accept, dismiss, dismissNotice } = useCoverageActions()
  const notice = profile.coverage_notice
  const updates = profile.pending_check_updates ?? []
  const showNotice = notice != null && !notice.dismissed && notice.notes.length > 0
  if (!showNotice && updates.length === 0) return null
  return (
    <div data-testid="profile-coverage-notes" className="space-y-3 px-4 py-3 sm:px-5">
      {showNotice && (
        <div role="status" data-testid="coverage-notice" className="flex flex-wrap items-start gap-x-3 gap-y-2">
          <ul className="min-w-0 flex-1 list-disc space-y-1 pl-4 text-sm text-muted-foreground">
            {notice.notes.map((n) => <li key={n}>{n}</li>)}
          </ul>
          <Button type="button" size="sm" variant="outline" className="max-md:h-10" onClick={() => dismissNotice.mutate()} disabled={dismissNotice.isPending}>Got it</Button>
        </div>
      )}
      {updates.map((u) => (
        <div key={u.id} data-testid={`check-update-${u.id}`} className="rounded-lg border bg-muted/30 p-3">
          <p className="text-sm"><strong className="font-medium">You edited <code className="font-mono text-[12px]">{u.path}</code>.</strong>{' '}
            <span className="text-muted-foreground">mifal kept it. The new version checks every part of the repo.</span></p>
          <details className="mt-1.5 text-xs">
            <summary className="cursor-pointer text-muted-foreground outline-none hover:text-foreground focus-visible:text-foreground">Show the diff</summary>
            <pre className="mt-1 max-h-64 max-w-full overflow-auto rounded-md bg-muted px-2.5 py-2 font-mono text-[11.5px] leading-snug">{u.diff}</pre>
          </details>
          <div className="mt-2 flex flex-wrap gap-2">
            <Button type="button" size="sm" className="max-md:h-10" data-testid={`check-update-accept-${u.id}`} onClick={() => accept.mutate(u.id)} disabled={accept.isPending || dismiss.isPending}>Use the new version</Button>
            <Button type="button" size="sm" variant="outline" className="max-md:h-10" data-testid={`check-update-keep-${u.id}`} onClick={() => dismiss.mutate(u.id)} disabled={accept.isPending || dismiss.isPending}>Keep mine</Button>
          </div>
        </div>
      ))}
    </div>
  )
}

function Actions({ view, className }: { view: RepoProfileView; className?: string }) {
  const run = useExploreActions()
  const busy = view.verifying || run.isPending
  const mode = run.isPending ? run.variables : null
  return (
    <div className={cn('flex flex-wrap items-center gap-2', className)}>
      <Button type="button" size="sm" className="max-md:h-10 max-sm:min-w-0 max-sm:whitespace-normal" data-testid="profile-reverify" disabled={busy} onClick={() => run.mutate('verify')}>
        {mode === 'verify' ? <LoaderCircleIcon className="animate-spin" /> : <RefreshCwIcon />} {view.profile ? 'Re-verify' : 'Verify'}
      </Button>
      <Button
        type="button"
        size="sm"
        variant="outline"
        className="max-md:h-10 max-sm:h-auto max-sm:min-h-10 max-sm:min-w-0 max-sm:whitespace-normal max-sm:py-1"
        data-testid="profile-explore"
        aria-describedby="profile-explore-note"
        disabled={busy}
        onClick={() => run.mutate('full')}
      >
        {mode === 'full' ? <LoaderCircleIcon className="animate-spin" /> : <CompassIcon />} Explore again
        <span className="text-xs font-normal text-muted-foreground">about $0.30</span>
      </Button>
      <span id="profile-explore-note" className="sr-only">A full explorer run: rewrites repo.md and the checks, and drafts a workflow</span>
    </div>
  )
}

function Header({ view, title = 'How this repo runs' }: { view: RepoProfileView; title?: string }) {
  const repo = useRepoId()
  const p = view.profile
  const when = p?.verified_at ?? view.checked_at
  return (
    <div className="flex flex-col gap-3 px-4 py-4 sm:flex-row sm:items-start sm:gap-x-4 sm:px-5">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <h2 id="profile-title" className="text-base font-semibold tracking-tight">{title}</h2>
          <ProfileStatusBadge view={view} href={explorePath(repo, view)} />
        </div>
        <p className="mt-1 flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
          {p?.base_sha && <span>On <code className="font-mono">{p.base_branch ?? 'base'}</code> <Hint text={p.base_sha}><code className="font-mono">{sha7(p.base_sha)}</code></Hint></span>}
          {when && <span>{p?.base_sha ? '· ' : ''}checked {formatRelative(when)}</span>}
          {!p?.base_sha && !when && <span>mifal runs your install and checks in a clean copy of the base branch, so agents know how this repo works.</span>}
        </p>
      </div>
      <Actions view={view} className="max-sm:grid max-sm:grid-cols-2 sm:shrink-0" />
    </div>
  )
}

export function ProfileCard() {
  const q = useProfile()
  return (
    <section aria-labelledby="profile-title" data-testid="profile-card" className="overflow-hidden rounded-xl border bg-card shadow-[var(--shadow-card)]">
      {q.isPending ? (
        <div className="space-y-3 p-4 sm:p-5" aria-busy="true" aria-label="Loading how this repo runs">
          <Skeleton className="h-6 w-56" />
          {[0, 1, 2].map((i) => <Skeleton key={i} className="h-9" />)}
        </div>
      ) : q.isError ? (
        <div role="alert" data-testid="profile-error" className="flex flex-wrap items-center gap-3 p-4 sm:p-5">
          <TriangleAlertIcon className="size-4 shrink-0 text-status-fail-text" aria-hidden />
          <p className="min-w-0 flex-1 text-sm"><span className="font-medium">Couldn’t load how this repo runs.</span> <span className="text-muted-foreground">{(q.error as Error).message}</span></p>
          <Button type="button" variant="outline" size="sm" className="max-md:h-10" onClick={() => void q.refetch()} disabled={q.isFetching}>Retry</Button>
        </div>
      ) : (
        <ProfileBody view={q.data} />
      )}
    </section>
  )
}

function ProfileBody({ view }: { view: RepoProfileView }) {
  const p = view.profile
  if (!p) {
    return (
      <div className="divide-y">
        <Header view={view} />
        <div data-testid="profile-empty" className="flex items-start gap-3 px-4 py-4 text-sm sm:px-5">
          <CircleDashedIcon className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />
          <p className="text-muted-foreground">
            <strong className="font-medium text-foreground">mifal hasn’t verified how to run this repo yet.</strong>{' '}
            {view.verifying
              ? 'The explorer is working on it now.'
              : 'Verify it once so agents use the install and check commands that really work.'}
          </p>
        </div>
      </div>
    )
  }
  return (
    <div className="divide-y">
      <Header view={view} />
      {view.stale && (
        <div data-testid="profile-stale" role="status" className="flex items-start gap-2.5 bg-status-warn/8 px-4 py-2.5 text-sm sm:px-5">
          <TriangleAlertIcon className="mt-0.5 size-4 shrink-0 text-status-warn-text" aria-hidden />
          <p>
            <strong className="font-medium">Stale:</strong>{' '}
            <span className="text-muted-foreground">setup files changed on {p.base_branch ?? 'the base branch'}. Re-verify to refresh.</span>
          </p>
        </div>
      )}
      {!view.stale && p.setup_note && (
        <p data-testid="profile-setup-note" className="px-4 py-2.5 text-sm text-muted-foreground sm:px-5">
          {p.setup_note}
          {p.setup_note_at && <> <Hint text={p.setup_note_at}><time dateTime={p.setup_note_at} data-testid="profile-setup-note-at" className="text-xs">· changed {formatRelative(p.setup_note_at)}</time></Hint></>}
        </p>
      )}
      <ul aria-label="Commands" className="divide-y">
        {commandRows(p).map((row) => <CommandLine key={row.key} row={row} />)}
      </ul>
      {(p.parts?.length ?? 0) > 0 && <CoverageTable parts={p.parts ?? []} />}
      <CoverageNotes profile={p} />
      <EnvRow profile={p} />
    </div>
  )
}
