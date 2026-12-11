import { Hint } from '@/components/hint'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CircleCheckIcon, CircleXIcon, ExternalLinkIcon, LoaderCircleIcon, RotateCwIcon, TriangleAlertIcon, WandSparklesIcon } from 'lucide-react'
import { toast } from 'sonner'
import {
  AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import { api, qk } from '@/lib/api/client'
import type { ProdActionResult, ProdRelease, ProdStatus } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { CopyCommand } from './HealthSection'
import { SectionCard } from './layout'
import { ProdSetupWizard } from './ProdSetupWizard'
import { SmokeCard } from './SmokeCard'
import { TogglesSetupCard } from './TogglesSetupCard'

const ACTION_LABEL: Record<ProdRelease['action'], string> = { deploy: 'Deploy', rollback: 'Rollback', restore: 'DB restore', dry_run: 'Dry run', toggle: 'Toggle' }
const SHA_RE = /^[0-9a-f]{7,40}$/

function safeUrl(url: string | null | undefined): string | null {
  return url && /^https?:\/\//i.test(url) ? url : null
}

function ResultBadge({ result }: { result: 'ok' | 'failed' }) {
  return (
    <span
      data-testid="prod-result"
      className={cn(
        'inline-flex h-5 items-center gap-1 rounded-full px-2 text-[11px] font-medium ring-1 ring-inset',
        result === 'ok' ? 'bg-status-ok/10 text-status-ok-text ring-status-ok/25' : 'bg-status-fail/10 text-status-fail-text ring-status-fail/25',
      )}
    >
      {result === 'ok' ? <CircleCheckIcon className="size-3" aria-hidden /> : <CircleXIcon className="size-3" aria-hidden />}
      {result}
    </span>
  )
}

function Missing({ status, onWizard }: { status: ProdStatus; onWizard: () => void }) {
  const [mkdir, ...rest] = status.setup_steps
  const copies = rest.filter((s) => s.startsWith('cp '))
  const notes = rest.filter((s) => !s.startsWith('cp '))
  return (
    <div data-testid="prod-missing" className="space-y-3 px-4 py-4 sm:px-5">
      <div className="flex items-start gap-2.5">
        <TriangleAlertIcon className="mt-0.5 size-4 shrink-0 text-status-warn-text" aria-hidden />
        <div className="min-w-0 text-sm">
          <p className="font-medium">Production is not set up for this repo.</p>
          <ul className="mt-1 list-disc pl-4 text-xs text-muted-foreground">
            {status.problems.map((p) => <li key={p} className="break-words">{p}</li>)}
          </ul>
        </div>
      </div>
      <div className="space-y-1.5">
        <Button type="button" className="max-md:h-11" data-testid="prod-wizard-open" onClick={onWizard}>
          <WandSparklesIcon aria-hidden />
          Set up with the wizard
        </Button>
        <p className="text-xs text-muted-foreground">A chat that reads your code, explains each production setting and saves your answers. Nothing is written until you confirm.</p>
      </div>
      <details data-testid="prod-manual">
        <summary className="cursor-pointer text-xs font-medium max-md:py-2">Set up by hand</summary>
        <ol className="mt-1.5 list-decimal space-y-2 pl-4 text-xs text-muted-foreground">
          <li>
            Create the folder and copy the templates. It stays on this machine: git ignores it and agents cannot read it.
            <CopyCommand command={[mkdir, ...copies].filter(Boolean).join('\n')} />
          </li>
          {notes.map((n) => <li key={n}>{n}</li>)}
          <li>Read <code className="font-mono">docs/prod.md</code> for the script contract, then press Re-check.</li>
        </ol>
      </details>
    </div>
  )
}

function DryRun({ repo }: { repo: string }) {
  const qc = useQueryClient()
  const [sha, setSha] = useState('')
  const valid = SHA_RE.test(sha.trim())
  const dry = useMutation({
    mutationFn: () => api.prodDryRun(repo, sha.trim()),
    onSuccess: () => void qc.invalidateQueries({ queryKey: qk.prod(repo) }),
    onError: (e: Error) => toast.error('Dry run failed', { description: e.message }),
  })
  const go = () => { if (valid && !dry.isPending) dry.mutate() }
  const out = dry.data?.result
  return (
    <div data-testid="prod-dry-run" className="space-y-2 px-4 py-4 sm:px-5">
      <div>
        <p className="text-sm font-medium">Dry run</p>
        <p className="mt-0.5 text-xs text-muted-foreground">Runs <code className="font-mono">deploy.sh deploy &lt;sha&gt; --dry-run</code>. Nothing is changed.</p>
      </div>
      <div className="flex flex-col gap-2 sm:flex-row">
        <Input
          data-testid="prod-dry-sha"
          aria-label="Commit sha"
          placeholder="commit sha (7 to 40 hex characters)"
          value={sha}
          autoComplete="off"
          spellCheck={false}
          className="h-11 font-mono sm:h-9"
          onChange={(e) => { setSha(e.target.value); dry.reset() }}
          onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); go() } }}
        />
        <Button type="button" variant="outline" data-testid="prod-dry-go" className="max-md:h-11" disabled={!valid || dry.isPending} onClick={go}>
          {dry.isPending && <LoaderCircleIcon className="animate-spin" />} Dry run
        </Button>
      </div>
      {dry.isPending && <p role="status" className="text-xs text-muted-foreground">Running dry run…</p>}
      {out && (
        <div data-testid="prod-dry-output" className="space-y-1.5 rounded-lg border bg-muted/40 p-3">
          <div className="flex flex-wrap items-center gap-2 text-xs"><ResultBadge result={out.status} /><span className="font-mono">{out.release}</span><span className="font-mono text-muted-foreground">{sha.trim().slice(0, 12)}</span></div>
          <pre className="max-h-64 overflow-auto font-mono text-xs leading-relaxed break-words whitespace-pre-wrap">{[out.summary, out.db_revision && `db revision: ${out.db_revision}`, out.logs_hint].filter(Boolean).join('\n')}</pre>
        </div>
      )}
    </div>
  )
}

function Restore({ repo, releases }: { repo: string; releases: string[] }) {
  const qc = useQueryClient()
  const [release, setRelease] = useState('')
  const [open, setOpen] = useState(false)
  const [typed, setTyped] = useState('')
  const [done, setDone] = useState<ProdActionResult | null>(null)
  const chosen = releases.includes(release) ? release : (releases[0] ?? '')
  const restore = useMutation({
    mutationFn: () => api.prodRestore(repo, chosen, typed),
    onSuccess: (r) => {
      setDone(r)
      setOpen(false)
      setTyped('')
      void qc.invalidateQueries({ queryKey: qk.prod(repo) })
      if (r.result.status === 'ok') toast.success(`Restored the database backup of ${r.entry.release}`)
      else toast.error('Restore failed', { description: r.result.summary })
    },
    onError: (e: Error) => toast.error('Restore failed', { description: e.message }),
  })
  const items = releases.map((r) => ({ value: r, label: r }))
  return (
    <div data-testid="prod-restore" className="space-y-2 px-4 py-4 sm:px-5">
      <div>
        <p className="text-sm font-medium">Restore DB backup</p>
        <p className="mt-0.5 text-xs text-muted-foreground">Replaces the production database with the backup taken for a release. Data written since is lost.</p>
      </div>
      {releases.length === 0 && <p className="text-xs text-muted-foreground">A release appears here after mifal has deployed one.</p>}
      <div className="flex flex-col gap-2 sm:flex-row">
        <Select value={chosen} items={items} disabled={releases.length === 0} onValueChange={(v) => setRelease(v as string)}>
          <SelectTrigger aria-label="Release to restore" data-testid="prod-restore-release" className="h-11 w-full font-mono sm:h-9 sm:max-w-xs">
            <SelectValue placeholder="No releases yet" />
          </SelectTrigger>
          <SelectContent alignItemWithTrigger={false}>
            {releases.map((r) => <SelectItem key={r} value={r} className="min-h-11 font-mono md:min-h-0">{r}</SelectItem>)}
          </SelectContent>
        </Select>
        <Button type="button" variant="destructive" data-testid="prod-restore-open" className="max-md:h-11" disabled={!chosen} onClick={() => { setTyped(''); setOpen(true) }}>
          Restore DB backup…
        </Button>
      </div>
      {done && (
        <p data-testid="prod-restore-result" role="status" className="flex flex-wrap items-center gap-2 text-xs">
          <ResultBadge result={done.result.status} /><span className="break-words">{done.result.summary}</span>
        </p>
      )}
      <AlertDialog open={open} onOpenChange={(o) => { if (!restore.isPending) setOpen(o) }}>
        <AlertDialogContent data-testid="prod-restore-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Restore the production database?</AlertDialogTitle>
            <AlertDialogDescription>
              This overwrites the live production database with the backup taken for release <span className="font-mono font-medium">{chosen}</span>.
              Everything written since that backup is lost, and it cannot be undone. Type the release name to confirm.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <Input
            data-testid="prod-restore-confirm-input"
            aria-label={`Type ${chosen} to confirm`}
            placeholder={chosen}
            value={typed}
            autoComplete="off"
            spellCheck={false}
            className="h-11 font-mono sm:h-9"
            onChange={(e) => setTyped(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && typed === chosen && !restore.isPending) { e.preventDefault(); restore.mutate() } }}
          />
          <AlertDialogFooter>
            <AlertDialogCancel className="max-md:h-11" disabled={restore.isPending}>Cancel</AlertDialogCancel>
            <Button
              type="button"
              variant="destructive"
              data-testid="prod-restore-confirm"
              className="max-md:h-11"
              disabled={typed !== chosen || restore.isPending}
              onClick={() => restore.mutate()}
            >
              {restore.isPending && <LoaderCircleIcon className="animate-spin" />} Restore database
            </Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}

function Live({ status }: { status: ProdStatus }) {
  const cur = status.current
  const url = safeUrl(cur?.url) ?? safeUrl(status.url)
  return (
    <div className="space-y-3 px-4 py-4 sm:px-5">
      <div data-testid="prod-url" className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-sm">
        <span className="text-xs text-muted-foreground">URL</span>
        {url ? (
          <a href={url} target="_blank" rel="noopener noreferrer" className="inline-flex min-w-0 items-center gap-1 break-all font-medium underline underline-offset-2">
            {url}<ExternalLinkIcon className="size-3.5 shrink-0" aria-hidden />
          </a>
        ) : <span className="text-muted-foreground">not set in prod.yaml</span>}
      </div>
      <div data-testid="prod-current" data-status={cur?.status} className="rounded-lg border bg-muted/30 p-3">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="text-xs text-muted-foreground">Live release</span>
          {cur?.status === 'ok' && <span className="font-mono text-sm font-medium" data-testid="prod-live-release">{cur.release}</span>}
          {cur && <ResultBadge result={cur.status} />}
        </div>
        {cur?.status === 'ok' && cur.db_revision && <p className="mt-1 text-xs text-muted-foreground">DB revision <span className="font-mono">{cur.db_revision}</span></p>}
        {cur?.summary && <p className={cn('mt-1 text-xs break-words', cur.status === 'failed' ? 'text-status-fail-text' : 'text-muted-foreground')}>{cur.summary}</p>}
        {cur?.status === 'failed' && cur.logs_hint && <pre className="mt-2 max-h-40 overflow-auto font-mono text-xs break-words whitespace-pre-wrap text-muted-foreground">{cur.logs_hint}</pre>}
      </div>
    </div>
  )
}

function History({ history }: { history: ProdRelease[] }) {
  return (
    <div data-testid="prod-history" className="px-4 py-4 sm:px-5">
      <p className="text-sm font-medium">History</p>
      {history.length === 0 ? (
        <p className="mt-1 text-xs text-muted-foreground">No deploys or rollbacks by mifal yet.</p>
      ) : (
        <ul className="mt-2 max-h-80 divide-y overflow-auto rounded-lg border">
          {history.map((h, i) => (
            <li key={`${h.at}-${i}`} data-testid="prod-history-row" className="flex min-w-0 flex-col gap-1 px-3 py-2.5 text-xs sm:flex-row sm:items-center sm:gap-3"><Hint text={`${h.release}${h.summary ? `: ${h.summary}` : ''}`}>
              <span className="flex shrink-0 items-center gap-2">
                <span className="min-w-20 font-medium">{ACTION_LABEL[h.action]}</span><ResultBadge result={h.result} />
              </span>
              <span className="min-w-0 flex-1 break-words">
                <span className="font-mono">{h.release}</span>
                {h.sha && <span className="ml-2 font-mono text-muted-foreground">{h.sha.slice(0, 7)}</span>}
                {h.db_revision && <span className="ml-2 text-muted-foreground">db {h.db_revision}</span>}
                {h.ticket && <span className="ml-2 text-muted-foreground">#{h.ticket}{h.run ? ` run ${h.run}` : ''}</span>}
              </span>
              <time dateTime={h.at} className="shrink-0 text-muted-foreground">{new Date(h.at).toLocaleString()}</time>
            </Hint></li>
          ))}
        </ul>
      )}
    </div>
  )
}

/** Production (docs/prod.md): setup state, live release, release log, dry run and DB restore. */
export function ProductionSection({ repo }: { repo: string }) {
  const q = useQuery({ queryKey: qk.prod(repo), queryFn: () => api.getProd(repo), staleTime: 15_000, refetchOnWindowFocus: false })
  const status = q.data
  // Lives here (not in Missing) so the "done" screen survives the section switching to Live after Apply.
  const [wizard, setWizard] = useState(false)
  const releases = status
    ? [...new Set([
      status.current?.status === 'ok' ? status.current.release : '',
      ...status.history.filter((h) => h.action === 'deploy' && h.result === 'ok').map((h) => h.release),
    ].filter(Boolean))]
    : []
  return (
    <SectionCard
      id="production"
      title="Production"
      description="How this repo reaches production, from the local .mifal/prod/ folder."
      action={
        <Button type="button" variant="outline" data-testid="prod-recheck" className="h-9 max-md:h-11" disabled={q.isFetching} onClick={() => void q.refetch()}>
          <RotateCwIcon className={cn(q.isFetching && 'animate-spin')} /> Re-check
        </Button>
      }
    >
      {q.isPending ? (
        <div data-testid="prod-loading" role="status" aria-label="Loading production" className="space-y-2 px-4 py-4 sm:px-5">
          <p className="text-xs text-muted-foreground">Checking the live release…</p>
          <Skeleton className="h-4 w-1/3" /><Skeleton className="h-16 w-full" />
        </div>
      ) : q.isError ? (
        <div role="alert" data-testid="prod-error" className="flex items-start gap-3 px-4 py-4 sm:px-5">
          <CircleXIcon className="mt-0.5 size-5 shrink-0 text-status-fail-text" aria-hidden />
          <div className="min-w-0 text-sm">
            <p className="font-medium">Couldn’t load production</p>
            <p className="mt-0.5 break-words text-xs text-muted-foreground">{(q.error as Error).message}</p>
            <Button type="button" variant="outline" size="sm" className="mt-2 max-md:h-11" onClick={() => void q.refetch()}>Try again</Button>
          </div>
        </div>
      ) : status && status.prod === 'none' ? (
        <Missing status={status} onWizard={() => setWizard(true)} />
      ) : status ? (
        <>
          <Live status={status} />
          <TogglesSetupCard repo={repo} />
          <SmokeCard repo={repo} onWizard={() => setWizard(true)} />
          <History history={status.history} />
          <DryRun repo={repo} />
          <Restore repo={repo} releases={releases} />
        </>
      ) : null}
      {wizard ? <ProdSetupWizard repo={repo} open={wizard} onOpenChange={setWizard} /> : null}
    </SectionCard>
  )
}
