import { DisabledReason } from '@/components/hint'
import { useState } from 'react'
import { LocateFixedIcon, PlusIcon, Trash2Icon, UsersIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import type { MachineIpResult, ServiceToggles, Tester } from '@/lib/api/types'
import { usePutTesters, useRefreshMachineIp } from './hooks'
import { MACHINE_LABEL } from './lib'

const IP_RE = /^[0-9a-fA-F:.]+$/

function machineMessage(r: MachineIpResult) {
  switch (r.outcome) {
    case 'added': return `Added ${r.machine_ip ?? ''} as this machine`
    case 'listed': return `Already a tester (as "${r.label ?? ''}")${r.previous_ip ? ` · removed stale ${r.previous_ip}` : ''}`
    case 'unchanged': return `${r.machine_ip ?? ''} is already this machine`
    case 'updated': return `Updated: ${r.previous_ip ?? ''} → ${r.machine_ip ?? ''}`
  }
}

function isMachine(t: Tester, machineIp: string | null) {
  return (machineIp !== null && t.ip === machineIp) || t.label === MACHINE_LABEL
}

/** The IP allowlist of one service, with this machine's IP marked (it is kept current automatically). */
function Editor({ service }: { service: ServiceToggles }) {
  const [rows, setRows] = useState<Tester[]>(service.testers)
  const [ip, setIp] = useState('')
  const [label, setLabel] = useState('')
  const save = usePutTesters()
  const machineIp = useRefreshMachineIp()
  const [machineResult, setMachineResult] = useState<{ ok: boolean; text: string } | null>(null)
  const serverJson = JSON.stringify(service.testers)
  const [base, setBase] = useState(serverJson)
  const [remoteChanged, setRemoteChanged] = useState(false)
  if (serverJson !== base) {
    // the list changed on the server (refetch, hourly machine refresh): follow it unless there are unsaved edits
    const rowsJson = JSON.stringify(rows)
    setBase(serverJson)
    setMachineResult(null)
    if (rowsJson === base || rowsJson === serverJson) {
      setRows(service.testers)
      setRemoteChanged(false)
    } else {
      setRemoteChanged(true)
    }
  }
  // the result line describes the list as it was: any edit or reload of the list drops it
  const edit = (next: Tester[]) => { setMachineResult(null); setRows(next) }
  const dirty = JSON.stringify(rows) !== serverJson
  const newIp = ip.trim()
  const badFormat = newIp !== '' && !IP_RE.test(newIp)
  const duplicate = newIp !== '' && !badFormat && rows.some((r) => r.ip === newIp)
  const invalid = badFormat || duplicate

  const add = () => {
    if (!newIp || invalid) return
    edit([...rows, { ip: newIp, label: label.trim() }])
    setIp('')
    setLabel('')
  }
  const applyCurrentIp = () => {
    setMachineResult(null)
    machineIp.mutate(service.repo, {
      onSuccess: (r) => setMachineResult({ ok: true, text: machineMessage(r) }),
      onError: (e) => {
        const text = (e as Error).message
        setMachineResult({ ok: false, text })
        toast.error('Could not update this machine\'s IP', { description: text })
      },
    })
  }
  const submit = () => {
    setMachineResult(null)
    save.mutate(
      { repo: service.repo, testers: rows },
      {
        onSuccess: () => toast.success('Testers saved', { description: service.name }),
        onError: (e) => toast.error('Could not save the testers', { description: (e as Error).message }),
      },
    )
  }

  return (
    <div data-testid={`testers-${service.repo}`}>
      {rows.length === 0 ? (
        <p data-testid="testers-empty" className="rounded-lg border border-dashed px-3 py-4 text-center text-sm text-muted-foreground">
          No testers yet. A toggle set to Testers is on for nobody until an IP is listed.
        </p>
      ) : (
        <ul className="divide-y rounded-lg border">
          {rows.map((r, i) => {
            const machine = isMachine(r, service.machine_ip)
            return (
              <li key={r.ip} data-testid="tester-row" className="flex flex-wrap items-center gap-2 px-3 py-2">
                <span className="font-mono text-sm">{r.ip}</span>
                {machine && (
                  <span data-testid="tester-machine" className="rounded-full bg-brand/15 px-2 py-0.5 text-[11px] font-medium text-foreground">
                    This machine
                  </span>
                )}
                <Input
                  aria-label={`Label for ${r.ip}`} value={r.label} maxLength={200} placeholder="Label"
                  disabled={machine} onChange={(e) => edit(rows.map((x, j) => (j === i ? { ...x, label: e.target.value } : x)))}
                  className="min-w-32 flex-1 max-md:h-11"
                />
                <DisabledReason reason={machine ? 'Kept current automatically' : null}>
                  <Button
                    type="button" variant="ghost" size="icon" aria-label={`Remove ${r.ip}`} disabled={machine} className="max-md:size-11"
                    onClick={() => edit(rows.filter((_, j) => j !== i))}
                  >
                    <Trash2Icon />
                  </Button>
                </DisabledReason>
              </li>
            )
          })}
        </ul>
      )}
      <form className="mt-3 flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); add() }}>
        <label className="flex min-w-36 flex-1 flex-col gap-1 text-xs text-muted-foreground">
          IP address
          <Input data-testid="tester-ip" value={ip} onChange={(e) => setIp(e.target.value)} placeholder="203.0.113.7" aria-invalid={invalid} className="font-mono max-md:h-11" />
        </label>
        <label className="flex min-w-36 flex-1 flex-col gap-1 text-xs text-muted-foreground">
          Label
          <Input data-testid="tester-label" value={label} maxLength={200} onChange={(e) => setLabel(e.target.value)} placeholder="Office" className="max-md:h-11" />
        </label>
        <Button type="submit" variant="outline" disabled={!newIp || invalid} data-testid="tester-add" className="max-md:h-11">
          <PlusIcon /> Add
        </Button>
      </form>
      {invalid && <p role="alert" className="mt-1.5 text-xs text-destructive">{badFormat ? 'Not a valid IP address.' : 'Already listed.'}</p>}
      {dirty && remoteChanged && (
        <p role="status" data-testid="testers-remote-changed" className="mt-3 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs">
          The list changed on the server while you were editing. Saving overwrites it; Discard loads the current list.
        </p>
      )}
      <div className="mt-4 flex flex-wrap items-center gap-2">
        <Button type="button" onClick={submit} disabled={!dirty || save.isPending} data-testid="testers-save" className="max-md:h-11">
          {save.isPending ? 'Saving…' : 'Save testers'}
        </Button>
        {dirty && <Button type="button" variant="ghost" className="max-md:h-11" onClick={() => { edit(service.testers); setRemoteChanged(false) }}>Discard</Button>}
        <Button
          type="button" variant="outline" onClick={applyCurrentIp} disabled={dirty || machineIp.isPending}
          data-testid="tester-use-my-ip" className="max-md:h-11 sm:ml-auto"
        >
          <LocateFixedIcon /> {machineIp.isPending ? 'Checking…' : 'Use my current IP'}
        </Button>
      </div>
      {dirty && <p className="mt-1.5 text-xs text-muted-foreground">Save or discard your edits to use your current IP.</p>}
      {machineResult && (
        <p
          role={machineResult.ok ? 'status' : 'alert'} data-testid="tester-machine-result"
          className={`mt-2 text-sm ${machineResult.ok ? 'text-muted-foreground' : 'text-destructive'}`}
        >
          {machineResult.text}
        </p>
      )}
    </div>
  )
}

export function TestersPanel({ services }: { services: ServiceToggles[] }) {
  const reachable = services.filter((s) => s.reachable)
  const [picked, setPicked] = useState<string | null>(null)
  const service = reachable.find((s) => s.repo === picked) ?? reachable[0]
  return (
    <section data-testid="testers-panel" aria-labelledby="testers-title" className="rounded-xl border bg-card p-4 sm:p-5">
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <UsersIcon className="size-4 text-muted-foreground" aria-hidden />
        <h2 id="testers-title" className="text-sm font-semibold">Testers</h2>
        {reachable.length > 1 && (
          <select
            aria-label="Service" value={service?.repo} data-testid="testers-service" onChange={(e) => setPicked(e.target.value)}
            className="ml-auto h-8 rounded-lg border border-input bg-transparent px-2.5 text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50 max-md:h-11"
          >
            {reachable.map((s) => <option key={s.repo} value={s.repo}>{s.name}</option>)}
          </select>
        )}
      </div>
      <p className="mb-3 text-sm text-muted-foreground">
        Toggles set to Testers are on only for these IPs. This machine&apos;s IP is refreshed every hour, when this page first loads, and when you press Use my current IP.
      </p>
      {service ? (
        <Editor key={service.repo} service={service} />
      ) : (
        <p className="text-sm text-muted-foreground">No service is reachable right now.</p>
      )}
    </section>
  )
}
