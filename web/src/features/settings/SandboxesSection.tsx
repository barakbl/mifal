import { useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CircleCheckIcon, CircleXIcon, LoaderCircleIcon, MoreHorizontalIcon, PlusIcon } from 'lucide-react'
import { toast } from 'sonner'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter,
  AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Skeleton } from '@/components/ui/skeleton'
import { useIsMobile } from '@/hooks/use-mobile'
import { api, qk } from '@/lib/api/client'
import type { SandboxView } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { SectionCard } from './layout'
import { SandboxSetupWizard, type SandboxSetupTarget } from './SandboxSetupWizard'

/** What the last test or job said: passed, failed with the reason, or never run. */
export function sandboxStatus(s: SandboxView): { kind: 'passed' | 'failed' | 'never' | 'broken' | 'busy'; text: string } {
  if (s.status === 'broken') return { kind: 'broken', text: s.problems[0] ?? 'Broken' }
  if (s.status === 'busy') return { kind: 'busy', text: s.last_job ? `In use by ${s.last_job.holder}` : 'In use' }
  const t = s.last_test
  if (t) return t.ok ? { kind: 'passed', text: `Passed: ${t.summary}` } : { kind: 'failed', text: `Failed: ${t.summary}` }
  if (s.last_job) return { kind: 'never', text: `Last used by ${s.last_job.holder}` }
  return { kind: 'never', text: 'Never run' }
}

function failureOf(s: SandboxView): string {
  const t = s.last_test
  if (t && !t.ok) return [t.summary, (t.log_tail || t.logs_hint || '').slice(-1500)].filter(Boolean).join('\n')
  return s.problems.join('\n')
}

type ActionId = 'test' | 'edit' | 'default' | 'remove' | 'repair'

function StatusLine({ s }: { s: SandboxView }) {
  const st = sandboxStatus(s)
  return (
    <p data-testid="sandbox-status" data-kind={st.kind} className={cn('flex min-w-0 items-start gap-1.5 text-xs', st.kind === 'passed' ? 'text-status-ok-text' : st.kind === 'failed' || st.kind === 'broken' ? 'text-status-fail-text' : 'text-muted-foreground')}>
      {st.kind === 'passed' ? <CircleCheckIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden /> : st.kind === 'failed' || st.kind === 'broken' ? <CircleXIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden /> : null}
      <span className="min-w-0 break-words">{st.text}</span>
    </p>
  )
}

function Row({ s, phone, testing, onAction }: { s: SandboxView; phone: boolean; testing: boolean; onAction: (a: ActionId, s: SandboxView) => void }) {
  const actions: [ActionId, string][] = [['test', 'Test'], ['edit', 'Edit'], ...(s.default ? [] : [['default', 'Make default'] as [ActionId, string]]), ['repair', 'Repair'], ['remove', 'Remove']]
  return (
    <div data-testid="sandbox-row" data-name={s.name} className="flex flex-col gap-2 p-4 sm:flex-row sm:items-start sm:justify-between">
      <div className="min-w-0 space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-mono text-sm font-medium">{s.name}</span>
          <span data-testid="sandbox-kind" className="rounded-full bg-muted px-2 py-0.5 text-[11px] font-medium">{s.kind === 'ssh' ? 'SSH' : 'Local'}</span>
          {s.default ? <span data-testid="sandbox-default" className="rounded-full bg-primary/10 px-2 py-0.5 text-[11px] font-medium text-primary">Default</span> : null}
        </div>
        <p className="break-all font-mono text-xs text-muted-foreground">{s.url || 'no URL'}</p>
        <StatusLine s={s} />
      </div>
      {phone ? (
        <DropdownMenu>
          <DropdownMenuTrigger render={<Button type="button" variant="outline" size={testing ? 'default' : 'icon'} aria-label={`Actions for ${s.name}`} className={cn('h-11 shrink-0 self-end', testing ? 'px-3' : 'size-11')} />}>
            {testing ? <><LoaderCircleIcon className="animate-spin" aria-hidden />Testing…</> : <MoreHorizontalIcon aria-hidden />}
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            {actions.map(([id, label]) => (
              <DropdownMenuItem key={id} variant={id === 'remove' ? 'destructive' : 'default'} className="min-h-11" disabled={id === 'test' && testing} onClick={() => onAction(id, s)}>{label}</DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      ) : (
        <div className="flex shrink-0 flex-wrap gap-1.5">
          {actions.map(([id, label]) => (
            <Button key={id} type="button" variant="outline" size="sm" disabled={id === 'test' && testing} onClick={() => onAction(id, s)}>
              {id === 'test' && testing ? <LoaderCircleIcon className="animate-spin" aria-hidden /> : null}{label}
            </Button>
          ))}
        </div>
      )}
    </div>
  )
}

export function SandboxesSection({ repo }: { repo: string }) {
  const qc = useQueryClient()
  const phone = useIsMobile()
  const list = useQuery({ queryKey: qk.sandboxes(repo), queryFn: () => api.getSandboxes(repo) })
  const [wizard, setWizard] = useState<{ target?: SandboxSetupTarget } | null>(null)
  const [removing, setRemoving] = useState<SandboxView | null>(null)
  // The title keeps the last name while the dialog animates closed.
  const lastRemoved = useRef<SandboxView | null>(null)
  if (removing) lastRemoved.current = removing
  const [testing, setTesting] = useState<string | null>(null)
  const refresh = () => qc.invalidateQueries({ queryKey: qk.sandboxes(repo) })

  const test = useMutation({
    mutationFn: (name: string) => { setTesting(name); return api.testSandbox(repo, name) },
    onSuccess: (res, name) => { (res.ok ? toast.success : toast.error)(`Sandbox ${name}: ${res.ok ? 'passed' : 'failed'}. ${res.summary}`) },
    onError: (e, name) => toast.error(`Sandbox ${name}: ${(e as Error).message}`),
    onSettled: () => { setTesting(null); void refresh() },
  })
  const makeDefault = useMutation({
    mutationFn: (name: string) => api.setDefaultSandbox(repo, name),
    onSuccess: () => void refresh(),
    onError: (e) => toast.error((e as Error).message),
  })
  const remove = useMutation({
    mutationFn: (name: string) => api.deleteSandbox(repo, name),
    onSuccess: () => void refresh(),
    onError: (e) => toast.error((e as Error).message),
    onSettled: () => setRemoving(null),
  })

  const onAction = (a: ActionId, s: SandboxView) => {
    if (a === 'test') test.mutate(s.name)
    else if (a === 'default') makeDefault.mutate(s.name)
    else if (a === 'remove') setRemoving(s)
    else if (a === 'edit') setWizard({ target: { name: s.name, mode: 'edit' } })
    else setWizard({ target: { name: s.name, mode: 'repair', failure: failureOf(s) } })
  }
  const sandboxes = list.data ?? []

  return (
    <SectionCard
      id="sandboxes" title="Sandboxes"
      description="Where a commit is tried before production: the Deploy screen’s Verify and the verify stage after a merge use one."
      action={sandboxes.length > 0 ? (
        <Button type="button" size="sm" className="max-md:h-11" onClick={() => setWizard({})} data-testid="sandbox-add"><PlusIcon aria-hidden />Add a sandbox</Button>
      ) : undefined}
    >
      {list.isPending ? (
        <div className="p-4"><Skeleton className="h-16 w-full" /></div>
      ) : list.isError ? (
        <p role="alert" className="p-4 text-sm text-status-fail-text">Could not load the sandboxes: {(list.error as Error).message}</p>
      ) : sandboxes.length === 0 ? (
        <div data-testid="sandboxes-empty" className="space-y-3 p-4">
          <p className="text-sm font-medium">No sandbox yet</p>
          <p className="text-xs text-muted-foreground">The Deploy screen’s Verify and the verify stage after a merge need a sandbox to smoke-test a commit in.</p>
          <Button type="button" className="max-md:h-11" onClick={() => setWizard({})} data-testid="sandbox-add-empty"><PlusIcon aria-hidden />Add a sandbox</Button>
        </div>
      ) : (
        sandboxes.map((s) => <Row key={s.name} s={s} phone={phone} testing={testing === s.name} onAction={onAction} />)
      )}

      {wizard ? (
        <SandboxSetupWizard
          key={wizard.target ? `${wizard.target.mode}-${wizard.target.name}` : 'new'}
          repo={repo} open existing={wizard.target}
          onOpenChange={(o) => { if (!o) { setWizard(null); void refresh() } }}
        />
      ) : null}

      <AlertDialog open={!!removing} onOpenChange={(o) => { if (!o && !remove.isPending) setRemoving(null) }}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Remove sandbox {(removing ?? lastRemoved.current)?.name}?</AlertDialogTitle>
            <AlertDialogDescription>
              Its folder under <code className="font-mono">.mifal/sandbox/</code> is deleted. A Verify that uses it will need another sandbox.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel className="max-md:h-11">Cancel</AlertDialogCancel>
            <AlertDialogAction variant="destructive" className="max-md:h-11" onClick={() => removing && remove.mutate(removing.name)}>Remove</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </SectionCard>
  )
}
