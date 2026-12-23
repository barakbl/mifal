import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { CircleCheckIcon, CircleXIcon, LoaderCircleIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { api, HttpError } from '@/lib/api/client'
import type { SshSpec } from '@/lib/api/types'

export const EMPTY_SSH: SshSpec = {
  host: '', hostname: '', user: '', ssh_port: null, identity_file: '', remote_dir: '', remote_port: null,
  template: 'ssh-process', ship: 'auto', min_disk_mb: 2048,
}

const BAD_WORD = /[\s\u0000-\u001f\u007f]/

/** A host, user or key path that cannot become an ssh option (the server's rule). */
function wordError(value: string, required: boolean): string {
  if (!value) return required ? 'Required.' : ''
  if (value.startsWith('-') || BAD_WORD.test(value)) return 'No spaces, and it must not start with "-".'
  return ''
}

function dirError(value: string): string {
  if (!value) return 'Required.'
  if (BAD_WORD.test(value) || /['"]/.test(value) || value.split('/').includes('..')) return 'No spaces, quotes or "..".'
  const parts = value.split('/').filter(Boolean)
  const ok = value.startsWith('~/') ? parts.length >= 2 : value.startsWith('/') && parts.length >= 2
  return ok ? '' : 'Use ~/folder or an absolute path with two or more parts, never / or ~.'
}

function diskError(value: number): string {
  return Number.isInteger(value) && value >= 0 ? '' : 'Enter a size'
}

function portError(value: number | null, required: boolean): string {
  if (value === null) return required ? 'Required.' : ''
  return Number.isInteger(value) && value >= 1 && value <= 65535 ? '' : '1 to 65535.'
}

/** The field errors by field name; an empty object means the spec is usable. */
export function sshErrors(s: SshSpec): Partial<Record<keyof SshSpec, string>> {
  const all: Partial<Record<keyof SshSpec, string>> = {
    host: wordError(s.host, true), hostname: wordError(s.hostname, false), user: wordError(s.user, false),
    identity_file: wordError(s.identity_file, false), remote_dir: dirError(s.remote_dir),
    remote_port: portError(s.remote_port, true), ssh_port: portError(s.ssh_port, false),
    min_disk_mb: diskError(s.min_disk_mb),
  }
  return Object.fromEntries(Object.entries(all).filter(([, v]) => v)) as Partial<Record<keyof SshSpec, string>>
}

/** Host, remote dir and remote port are filled in and valid. */
export function sshReady(s: SshSpec | null | undefined): s is SshSpec {
  return !!s && Object.keys(sshErrors(s)).length === 0
}

/** Empty is null (not set); text that is not only digits is NaN, which the port check rejects. */
function toPort(raw: string): number | null {
  const t = raw.trim()
  if (!t) return null
  return /^\d+$/.test(t) ? Number.parseInt(t, 10) : Number.NaN
}

/** Disk size: empty or non-numeric text is NaN, which fails the size check; an explicit 0 is valid (it turns the check off). */
function toDisk(raw: string): number {
  return toPort(raw) ?? Number.NaN
}

function Field({ label, error, hint, children }: { label: string; error?: string; hint?: string; children: React.ReactNode }) {
  return (
    <label className="block min-w-0 space-y-1 text-xs font-medium">
      {label}
      {children}
      {error ? <span role="alert" className="block font-normal text-status-fail-text">{error}</span>
        : hint ? <span className="block font-normal text-muted-foreground">{hint}</span> : null}
    </label>
  )
}

export function SandboxSshFields({ repo, value, onChange, template }: {
  repo: string; value: SshSpec; onChange: (next: SshSpec) => void; template: 'process' | 'compose'
}) {
  const [touched, setTouched] = useState(false)
  // What was typed in the number fields, so text that is not a number stays visible (and flagged) instead of vanishing.
  const [raw, setRaw] = useState<Partial<Record<'remote_port' | 'ssh_port' | 'min_disk_mb', string>>>({})
  const errors = sshErrors(value)
  const ready = Object.keys(errors).length === 0
  const spec: SshSpec = { ...value, template: template === 'compose' ? 'ssh-compose' : 'ssh-process' }
  const access = useMutation({ mutationFn: () => api.sandboxSshAccess(repo, spec) })
  const prereq = useMutation({ mutationFn: () => api.sandboxSshPrerequisites(repo, spec) })
  const preview = useMutation({ mutationFn: () => api.sandboxSshConfigBlock(repo, spec) })
  const write = useMutation({ mutationFn: () => api.sandboxSshConfigBlockWrite(repo, spec, true) })

  const set = (patch: Partial<SshSpec>) => {
    access.reset(); prereq.reset(); preview.reset(); write.reset()
    onChange({ ...value, ...patch })
  }
  const numberText = (k: 'remote_port' | 'ssh_port' | 'min_disk_mb', parse: (t: string) => number | null): string => {
    const typed = raw[k]
    const v = value[k]
    if (typed !== undefined && Object.is(parse(typed), v)) return typed
    return v === null || v === undefined || Number.isNaN(v) ? '' : String(v)
  }
  const setNumber = (k: 'remote_port' | 'ssh_port' | 'min_disk_mb', text: string, n: number | null) => {
    setRaw((r) => ({ ...r, [k]: text }))
    set({ [k]: n } as Partial<SshSpec>)
  }
  const show = (k: keyof SshSpec) => (touched ? errors[k] : undefined)
  const writeExists = write.error instanceof HttpError && write.error.status === 409

  const checkAccess = () => {
    setTouched(true)
    if (!ready) return
    access.mutate(undefined, {
      onSuccess: (res) => { if (res.missing_alias) preview.mutate() },
    })
  }
  const checkHost = () => {
    setTouched(true)
    if (ready) prereq.mutate()
  }
  const addBlock = () => {
    if (!window.confirm(`Add the Host block for ${value.host} to ~/.ssh/config?`)) return
    write.mutate(undefined, { onSuccess: () => access.mutate() })
  }
  const busy = access.isPending || prereq.isPending || write.isPending

  return (
    <div data-testid="sandbox-ssh-fields" className="@container space-y-3 rounded-lg border p-3">
      <p className="text-xs text-muted-foreground">
        The remote machine. Use a host from your <code className="font-mono">~/.ssh/config</code> or a name you can reach. mifal never stores a key or a password: ssh signs in through your agent.
      </p>
      <div className="grid gap-3 @sm:grid-cols-2">
        <Field label="Host" error={show('host')} hint="An alias or a name, e.g. staging-box">
          <Input aria-label="Host" value={value.host} onChange={(e) => set({ host: e.target.value.trim() })} className="font-mono max-md:h-11" autoCapitalize="none" autoCorrect="off" spellCheck={false} />
        </Field>
        <Field label="User" error={show('user')} hint="Optional">
          <Input aria-label="User" value={value.user} onChange={(e) => set({ user: e.target.value.trim() })} className="font-mono max-md:h-11" autoCapitalize="none" autoCorrect="off" spellCheck={false} />
        </Field>
        <Field label="Remote folder" error={show('remote_dir')} hint="~/mifal-sandbox/app or an absolute path">
          <Input aria-label="Remote folder" value={value.remote_dir} onChange={(e) => set({ remote_dir: e.target.value.trim() })} className="font-mono max-md:h-11" autoCapitalize="none" autoCorrect="off" spellCheck={false} />
        </Field>
        <Field label="App port on the host" error={show('remote_port')} hint="Where the app listens there">
          <Input aria-label="App port on the host" inputMode="numeric" value={numberText('remote_port', toPort)} onChange={(e) => setNumber('remote_port', e.target.value, toPort(e.target.value))} className="font-mono max-md:h-11" />
        </Field>
        <Field label="SSH port" error={show('ssh_port')} hint="Optional, default 22">
          <Input aria-label="SSH port" inputMode="numeric" value={numberText('ssh_port', toPort)} onChange={(e) => setNumber('ssh_port', e.target.value, toPort(e.target.value))} className="font-mono max-md:h-11" />
        </Field>
        <Field label="Key file" error={show('identity_file')} hint="A path only, never the key itself">
          <Input aria-label="Key file" value={value.identity_file} onChange={(e) => set({ identity_file: e.target.value.trim() })} className="font-mono max-md:h-11" autoCapitalize="none" autoCorrect="off" spellCheck={false} />
        </Field>
      </div>
      <details className="rounded-lg border text-xs" open={touched && !!errors.min_disk_mb ? true : undefined}>
        <summary className="cursor-pointer px-3 py-2 font-medium">Advanced</summary>
        <p data-testid="sandbox-ssh-advanced-hint" className="border-t px-3 pt-3 text-muted-foreground">
          Address and Ship are used only for the checks and the config block. They are not saved in sandbox.yaml, so Edit shows them at their defaults.
        </p>
        <div className="grid gap-3 p-3 @lg:grid-cols-3">
          <Field label="Address" error={show('hostname')} hint="Only to add a new Host block">
            <Input aria-label="Address" value={value.hostname} onChange={(e) => set({ hostname: e.target.value.trim() })} className="font-mono max-md:h-11" />
          </Field>
          <Field label="Ship the commit by">
            <select
              aria-label="Ship the commit by" value={value.ship} onChange={(e) => set({ ship: e.target.value as SshSpec['ship'] })}
              className="h-8 w-full min-w-0 rounded-lg border border-input bg-transparent px-2 text-base transition-colors outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 md:text-sm dark:bg-input/30 dark:[&>option]:bg-popover max-md:h-11"
            >
              <option value="auto">Automatic</option><option value="git">git fetch</option><option value="rsync">rsync</option>
            </select>
          </Field>
          <Field label="Free disk needed (MB)" error={show('min_disk_mb')}>
            <Input aria-label="Free disk needed (MB)" inputMode="numeric" placeholder="2048" aria-invalid={show('min_disk_mb') ? true : undefined} value={numberText('min_disk_mb', toDisk)} onChange={(e) => setNumber('min_disk_mb', e.target.value, toDisk(e.target.value))} className="font-mono max-md:h-11" />
          </Field>
        </div>
      </details>

      <div className="flex flex-wrap gap-2">
        <Button type="button" variant="outline" size="sm" className="max-md:h-11" disabled={busy} onClick={checkAccess} data-testid="sandbox-ssh-check-access">
          {access.isPending ? <LoaderCircleIcon className="animate-spin" aria-hidden /> : null}Check access
        </Button>
        <Button type="button" variant="outline" size="sm" className="max-md:h-11" disabled={busy} onClick={checkHost} data-testid="sandbox-ssh-check-host">
          {prereq.isPending ? <LoaderCircleIcon className="animate-spin" aria-hidden /> : null}Check the host
        </Button>
      </div>

      {access.isError ? <p role="alert" className="text-xs break-words text-status-fail-text">{(access.error as Error).message}</p> : null}
      {access.data ? (
        <div data-testid="sandbox-ssh-access" data-ok={access.data.ok} role="status" className="space-y-1 text-xs">
          <p className="flex items-start gap-2 font-medium">
            {access.data.ok ? <CircleCheckIcon className="mt-0.5 size-4 shrink-0 text-status-ok-text" aria-hidden /> : <CircleXIcon className="mt-0.5 size-4 shrink-0 text-status-fail-text" aria-hidden />}
            <span className="min-w-0 break-words">{access.data.ok ? 'Access works' : 'No access'}: {access.data.summary}</span>
          </p>
          {access.data.hint ? <p className="break-words text-muted-foreground">{access.data.hint}</p> : null}
        </div>
      ) : null}
      {preview.data && !write.isSuccess ? (
        <div data-testid="sandbox-ssh-block" className="space-y-2 text-xs">
          <p className="text-muted-foreground">This block would be added to <code className="font-mono">{preview.data.path}</code>:</p>
          <pre className="overflow-auto whitespace-pre-wrap break-words rounded-lg border bg-muted/30 p-2.5 font-mono">{preview.data.block}</pre>
          {preview.data.exists || writeExists ? (
            <p className="text-muted-foreground">That host is already in the file. Check its address there.</p>
          ) : (
            <Button type="button" variant="outline" size="sm" className="max-md:h-11" disabled={busy || !value.hostname} onClick={addBlock} data-testid="sandbox-ssh-write-block">
              Add to ~/.ssh/config
            </Button>
          )}
          {!value.hostname && !preview.data.exists ? <p className="text-muted-foreground">Fill in the address under Advanced to add it.</p> : null}
        </div>
      ) : null}
      {write.isError && !writeExists ? <p role="alert" className="text-xs break-words text-status-fail-text">{(write.error as Error).message}</p> : null}
      {prereq.isError ? <p role="alert" className="text-xs break-words text-status-fail-text">{(prereq.error as Error).message}</p> : null}
      {prereq.data ? (
        <div data-testid="sandbox-ssh-prereqs" data-ok={prereq.data.ok} role="status" className="space-y-2 text-xs">
          <p className="font-medium">{prereq.data.summary}</p>
          <ul className="space-y-1.5">
            {prereq.data.items.map((it) => (
              <li key={it.id} className="space-y-1">
                <p className="flex items-start gap-2">
                  {it.ok ? <CircleCheckIcon className="mt-0.5 size-4 shrink-0 text-status-ok-text" aria-hidden /> : <CircleXIcon className="mt-0.5 size-4 shrink-0 text-status-fail-text" aria-hidden />}
                  <span className="min-w-0 break-words"><span className="font-medium">{it.label}</span>{it.detail ? <span className="text-muted-foreground"> · {it.detail}</span> : null}</span>
                </p>
                {!it.ok && it.fix ? <code className="ml-6 block overflow-auto whitespace-pre-wrap break-words rounded border bg-muted/30 p-1.5 font-mono">{it.fix}</code> : null}
              </li>
            ))}
          </ul>
          <p className="text-muted-foreground">mifal never runs these fixes: run them on the host yourself.</p>
        </div>
      ) : null}
    </div>
  )
}
