import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CircleCheckIcon, CircleXIcon, ClipboardCopyIcon, ExternalLinkIcon, LoaderCircleIcon, RotateCwIcon, ToggleRightIcon } from 'lucide-react'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { StatusBadge } from '@/components/run-status'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { api, qk } from '@/lib/api/client'
import type { TogglesSetupView } from '@/lib/api/types'
import { cn } from '@/lib/utils'

const STATE_LABEL: Record<TogglesSetupView['state'], string> = {
  not_set_up: 'Not set up',
  ticket_open: 'Setup ticket open',
  waiting_deploy: 'Merged, waiting for deploy',
  cannot_connect: 'Deployed, cannot connect',
  connected: 'Connected',
}

function safeUrl(url: string | null | undefined): string | null {
  return url && /^https?:\/\//i.test(url) ? url : null
}

/** Copies one token on click. The value goes from the server to the clipboard and is never put in the page, except
 *  when the browser refuses the clipboard: then it is shown once, in a field to copy by hand, until Done. */
function CopyToken({ repo, which, label, name }: { repo: string; which: 'admin' | 'smoke'; label: string; name: string }) {
  const [busy, setBusy] = useState(false)
  const [fallback, setFallback] = useState<string | null>(null)
  const copy = async () => {
    setBusy(true)
    // the clipboard is asked inside the click, with the fetch still pending: Safari keeps the user gesture that way
    const value = api.revealTogglesToken(repo, which).then((r) => r.value)
    value.catch(() => undefined)
    try {
      if (typeof ClipboardItem !== 'undefined' && navigator.clipboard?.write) {
        await navigator.clipboard.write([new ClipboardItem({ 'text/plain': value.then((v) => new Blob([v], { type: 'text/plain' })) })])
      } else {
        await navigator.clipboard.writeText(await value)
      }
      toast.success(`Copied the ${label} token`)
    } catch (e) {
      try {
        setFallback(await value)
        toast.error('Could not copy the token', { description: 'Your browser refused. Copy it from the field below.' })
      } catch {
        toast.error('Could not copy the token', { description: (e as Error).message })
      }
    } finally {
      setBusy(false)
    }
  }
  return (
    <li className="flex flex-col gap-1.5">
      <div className="flex flex-col gap-1.5 sm:flex-row sm:items-center sm:justify-between">
        <div className="min-w-0 text-xs">
          <code className="font-mono font-medium break-all">{label}</code>
          <span className="text-muted-foreground"> — copies mifal’s stored value (<code className="font-mono break-all">{name}</code>)</span>
        </div>
        <Button
          type="button" variant="outline" size="sm" data-testid={`toggles-copy-${which}`} className="max-md:h-11"
          disabled={busy} onClick={() => void copy()}
          aria-label={`Copy the ${label} value`}
        >
          {busy ? <LoaderCircleIcon className="animate-spin" aria-hidden /> : <ClipboardCopyIcon aria-hidden />} Copy value
        </Button>
      </div>
      {fallback !== null ? (
        <div className="flex flex-col gap-1.5 sm:flex-row sm:items-center">
          <Input
            readOnly ref={(el) => el?.focus()} value={fallback} data-testid={`toggles-fallback-${which}`} aria-label={`${label} value, shown once`}
            className="h-11 min-w-0 flex-1 font-mono sm:h-9" onFocus={(e) => e.currentTarget.select()}
          />
          <Button type="button" variant="ghost" size="sm" data-testid={`toggles-fallback-done-${which}`} className="max-md:h-11" onClick={() => setFallback(null)}>Done</Button>
        </div>
      ) : null}
    </li>
  )
}

function ProdStep({ repo, view }: { repo: string; view: TogglesSetupView }) {
  const [adminName, smokeName, proxies] = view.prod_env_names
  return (
    <div data-testid="toggles-prod-step" className="space-y-2 rounded-lg border bg-muted/40 p-3">
      <p className="text-xs font-medium">In prod’s environment, set:</p>
      <ul className="space-y-2">
        <CopyToken repo={repo} which="admin" label={adminName} name={view.admin_env} />
        <CopyToken repo={repo} which="smoke" label={smokeName} name={view.smoke_env} />
      </ul>
      <p className="text-xs text-muted-foreground">
        Each click copies the value once; it is never shown here. Also set <code className="font-mono">{proxies}</code> to the
        IPs or CIDRs of your reverse proxies, so the service reads the caller’s real IP.
      </p>
    </div>
  )
}

function Body({ view }: { view: TogglesSetupView }) {
  const t = view.ticket
  const link = safeUrl(t?.url)
  const ticket = t ? (
    <span className="inline-flex flex-wrap items-center gap-2">
      {link ? (
        <a href={link} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-medium underline-offset-2 hover:underline touch-target-inline" data-testid="toggles-ticket-link">
          #{t.number}<ExternalLinkIcon className="size-3" aria-hidden />
        </a>
      ) : <span className="font-medium">#{t.number}</span>}
      {t.state === 'open' && t.run_status ? <StatusBadge status={t.run_status} /> : null}
      {t.state === 'open' && t.run_current.length > 0 ? <span className="text-xs text-muted-foreground">{t.run_current.join(', ')}</span> : null}
    </span>
  ) : null
  switch (view.state) {
    case 'ticket_open':
      return <p className="text-sm">The setup ticket {ticket} is open. mifal waits for it to merge and deploy.</p>
    case 'waiting_deploy':
      return <p className="text-sm">The setup ticket {ticket} is merged. mifal waits for the deploy that has its commit.</p>
    case 'cannot_connect':
      return (
        <div role="alert" data-testid="toggles-reason" className="space-y-1 text-sm break-words">
          <p className="flex items-start gap-1.5 font-medium"><CircleXIcon className="mt-0.5 size-4 shrink-0 text-status-fail-text" aria-hidden /><span className="min-w-0 break-words">{view.reason || 'mifal cannot connect to the service.'}</span></p>
          {view.hint ? <p className="break-words text-xs text-muted-foreground">{view.hint}</p> : null}
          {ticket ? <p className="text-xs text-muted-foreground">Setup ticket {ticket}</p> : null}
        </div>
      )
    case 'connected':
      return (
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
          <CircleCheckIcon className="size-4 shrink-0 text-status-ok-text" aria-hidden />
          <span data-testid="toggles-count">{view.toggle_count ?? 0} {view.toggle_count === 1 ? 'toggle' : 'toggles'}</span>
          <Link to="/toggles" className="inline-flex items-center font-medium underline-offset-2 hover:underline touch-target-inline" data-testid="toggles-link">Open the Toggles page</Link>
        </p>
      )
    default:
      return null
  }
}

export function TogglesSetupCard({ repo }: { repo: string }) {
  const qc = useQueryClient()
  const q = useQuery({
    queryKey: qk.togglesSetup(repo),
    queryFn: () => api.getTogglesSetup(repo),
    staleTime: 15_000,
    refetchOnWindowFocus: false,
    refetchInterval: (query) => (query.state.data?.state === 'ticket_open' || query.state.data?.state === 'waiting_deploy' ? 15_000 : false),
  })
  const put = (v: TogglesSetupView) => qc.setQueryData(qk.togglesSetup(repo), v)
  const start = useMutation({
    mutationFn: () => api.startTogglesSetup(repo),
    onSuccess: (v) => { put(v); toast.success(v.ticket ? `Opened setup ticket #${v.ticket.number}` : 'Toggle support is being set up') },
    onError: (e: Error) => toast.error('Could not start the setup', { description: e.message }),
  })
  const [unchanged, setUnchanged] = useState(false)
  const check = useMutation({
    mutationFn: () => api.checkTogglesSetup(repo),
    onSuccess: (v) => {
      const before = qc.getQueryData<TogglesSetupView>(qk.togglesSetup(repo))
      setUnchanged(!!before && before.state === v.state && before.reason === v.reason && before.toggle_count === v.toggle_count)
      put(v)
    },
    onError: (e: Error) => toast.error('Check failed', { description: e.message }),
  })
  const view = q.data
  const busy = start.isPending || check.isPending
  return (
    <div data-testid="toggles-setup" className="space-y-3 px-4 py-4 sm:px-5">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <h3 className="flex min-w-0 flex-1 items-center gap-2 text-sm font-medium">
          <ToggleRightIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden />
          Feature toggles
          {view ? (
            <span
              data-testid="toggles-state"
              className={cn(
                'rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset',
                view.state === 'connected' ? 'bg-status-ok/10 text-status-ok-text ring-status-ok/25'
                  : view.state === 'cannot_connect' ? 'bg-status-fail/10 text-status-fail-text ring-status-fail/25'
                    : 'bg-muted text-muted-foreground ring-border',
              )}
            >
              {STATE_LABEL[view.state]}
            </span>
          ) : null}
        </h3>
        {view && view.state !== 'not_set_up' ? (
          <Button type="button" variant="outline" size="sm" data-testid="toggles-check" className="max-md:h-11" disabled={busy} onClick={() => check.mutate()}>
            <RotateCwIcon className={cn(check.isPending && 'animate-spin')} aria-hidden /> Check again
          </Button>
        ) : null}
      </div>
      <p role="status" aria-live="polite" data-testid="toggles-checked" className="text-xs text-muted-foreground empty:hidden">
        {check.isPending ? 'Checking…' : view?.checked_at ? `Checked ${new Date(view.checked_at).toLocaleTimeString()}${unchanged ? ', no change' : ''}` : ''}
      </p>
      {q.isPending ? (
        <p role="status" className="text-xs text-muted-foreground">Checking the toggle service…</p>
      ) : q.isError || !view ? (
        <p role="alert" data-testid="toggles-error" className="break-words text-xs text-status-fail-text">Couldn’t load the toggle setup: {(q.error as Error | null)?.message ?? 'unknown error'}</p>
      ) : (
        <>
          {view.state === 'cannot_connect' && !view.ticket ? (
            <div className="space-y-2">
              <Body view={view} />
              <Button type="button" data-testid="toggles-start" className="max-md:h-11 max-md:w-full" disabled={busy} onClick={() => start.mutate()}>
                {start.isPending ? <LoaderCircleIcon className="animate-spin" aria-hidden /> : null} Add feature toggle support
              </Button>
            </div>
          ) : view.state === 'not_set_up' ? (
            <div className="space-y-2">
              <p className="text-sm text-muted-foreground">
                Feature toggles let each new feature ship Off, switch to Testers (your own IPs) and then On. mifal runs the smoke
                tests on both paths and opens a cleanup ticket once a toggle has been On for a while.
              </p>
              <Button type="button" data-testid="toggles-start" className="max-md:h-11 max-md:w-full" disabled={busy} onClick={() => start.mutate()}>
                {start.isPending ? <LoaderCircleIcon className="animate-spin" aria-hidden /> : null} Add feature toggle support
              </Button>
              <p className="text-xs text-muted-foreground">Opens one setup ticket in Ready and generates the two tokens in this repo’s <code className="font-mono">.env</code>. Until it is connected, new tickets get no toggle.</p>
            </div>
          ) : (
            <Body view={view} />
          )}
          {view.state !== 'not_set_up' && view.state !== 'connected' ? <ProdStep repo={repo} view={view} /> : null}
        </>
      )}
    </div>
  )
}
