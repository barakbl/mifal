import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CircleCheckIcon, CircleXIcon, LoaderCircleIcon, SendIcon } from 'lucide-react'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter,
  AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { DisabledReason } from '@/components/hint'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { api, HttpError, qk } from '@/lib/api/client'
import type { DraftChatMessage, SandboxDraft, SandboxProofJob } from '@/lib/api/types'
import { useRadioGroupKeys } from '@/components/radio-group-keys'
import { cn } from '@/lib/utils'
import { EMPTY_SSH, SandboxSshFields, sshReady } from './SandboxSshFields'

export interface SandboxSetupTarget {
  /** the existing sandbox the wizard opens on: Edit (its files) or Repair (its files and the last failure) */
  name: string
  mode: 'edit' | 'repair'
  /** Repair: the last failure, put in the first chat message */
  failure?: string
}

type Stage = 'kind' | 'explore' | 'review' | 'done'

const EMPTY: SandboxDraft = {
  name: 'local', kind: 'local', template: 'process', sandbox_sh: '', url: 'http://127.0.0.1:{port}', ready_timeout_s: 60,
  env: [], seed_command: '', files: {}, reasons: [],
}
const NAME_RE = /^[a-z0-9][a-z0-9-]{0,39}$/

/** The draft as the server takes it: host details only for an SSH draft whose details are valid. */
function wire(d: SandboxDraft): SandboxDraft {
  if (d.kind === 'ssh' && sshReady(d.ssh)) return d
  const { ssh: _unused, ...rest } = d
  void _unused
  return rest
}

function Reasons({ draft }: { draft: SandboxDraft }) {
  return (
    <div data-testid="sandbox-wizard-reasons" className="space-y-2">
      <p className="text-xs font-medium">What the wizard chose</p>
      {draft.reasons.length === 0 ? (
        <p className="text-xs text-muted-foreground">Exploring the repository…</p>
      ) : (
        <ul className="space-y-1.5">
          {draft.reasons.map((r, i) => (
            <li key={`${r.key}-${i}`} data-testid="sandbox-wizard-reason" className="text-xs">
              <span className="font-medium">{r.key}</span>
              <span className="text-muted-foreground"> · {r.text}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function DraftView({ draft }: { draft: SandboxDraft }) {
  const files = Object.entries(draft.files)
  const rows: [string, string][] = [
    ['Name', draft.name], ['Kind', draft.kind === 'ssh' ? 'SSH' : 'Local'], ['Template', draft.template], ['URL', draft.url],
    ...(draft.kind === 'ssh' && draft.ssh ? [
      ['Host', draft.ssh.host], ['User', draft.ssh.user], ['Remote folder', draft.ssh.remote_dir], ['Remote port', String(draft.ssh.remote_port ?? '')],
    ] as [string, string][] : []),
    ['Ready within', `${draft.ready_timeout_s}s`], ['Variables (.env)', draft.env.join(', ')], ['Seed command', draft.seed_command],
  ]
  return (
    <div data-testid="sandbox-wizard-draft" className="space-y-3">
      <p className="text-sm font-medium">Draft</p>
      <dl className="divide-y rounded-lg border text-xs">
        {rows.map(([k, v]) => (
          <div key={k} className="grid grid-cols-[7rem_1fr] gap-2 px-3 py-2">
            <dt className="text-muted-foreground">{k}</dt>
            <dd className="min-w-0 break-words font-mono">{v || <span className="font-sans text-muted-foreground">none</span>}</dd>
          </div>
        ))}
      </dl>
      {[['sandbox.sh', draft.sandbox_sh] as const, ...files].filter(([, text]) => text).map(([fname, text]) => (
        <details key={fname} className="rounded-lg border text-xs">
          <summary className="cursor-pointer px-3 py-2 font-mono">{fname}</summary>
          <pre className="max-h-48 overflow-auto whitespace-pre-wrap break-words border-t bg-muted/30 p-2.5 font-mono">{text}</pre>
        </details>
      ))}
    </div>
  )
}

function ProofView({ job, pending, error }: { job: SandboxProofJob | undefined; pending: boolean; error: Error | null }) {
  if (error) {
    return <p role="alert" data-testid="sandbox-proof-error" className="text-xs text-status-fail-text break-words">{error.message}</p>
  }
  if (pending || job?.state === 'running') {
    return (
      <p data-testid="sandbox-proof-running" role="status" className="flex items-center gap-2 text-xs text-muted-foreground">
        <LoaderCircleIcon className="size-3.5 animate-spin" aria-hidden />
        Proving the draft{job?.phase ? ` (${job.phase})` : ''}…
      </p>
    )
  }
  if (!job) return <p className="text-xs text-muted-foreground">Not proven yet. The proof starts the draft on the default branch head, waits for the URL, runs the smoke checks if the repo has them, and stops it again.</p>
  const ok = job.state === 'passed'
  return (
    <div data-testid="sandbox-proof-result" data-state={job.state} className="space-y-2 text-xs">
      <p className="flex items-start gap-2 font-medium">
        {ok ? <CircleCheckIcon className="mt-0.5 size-4 shrink-0 text-status-ok-text" aria-hidden /> : <CircleXIcon className="mt-0.5 size-4 shrink-0 text-status-fail-text" aria-hidden />}
        <span className="min-w-0 break-words">{ok ? 'Proof passed' : 'Proof failed'}: {job.summary}</span>
      </p>
      {job.log_tail ? <pre data-testid="sandbox-proof-log" className="max-h-56 overflow-auto whitespace-pre-wrap break-words rounded-lg border bg-muted/30 p-2.5 font-mono">{job.log_tail}</pre> : null}
    </div>
  )
}

const KINDS = [['local', 'Local', 'On this machine, from a temporary checkout.'], ['ssh', 'SSH', 'On another machine you can reach over SSH.']] as const

export function SandboxSetupWizard({ repo, open, onOpenChange, existing }: {
  repo: string; open: boolean; onOpenChange: (open: boolean) => void; existing?: SandboxSetupTarget
}) {
  const qc = useQueryClient()
  const [stage, setStage] = useState<Stage>(existing ? 'explore' : 'kind')
  const [messages, setMessages] = useState<DraftChatMessage[]>([])
  const [draft, setDraft] = useState<SandboxDraft>(existing ? { ...EMPTY, name: existing.name } : EMPTY)
  const pickKind = (k: 'local' | 'ssh') => setDraft((d) => ({ ...d, kind: k, ssh: k === 'ssh' ? (d.ssh ?? EMPTY_SSH) : d.ssh }))
  const kindKeys = useRadioGroupKeys(KINDS.length, (i) => pickKind(KINDS[i][0]))
  const [ready, setReady] = useState(false)
  const [text, setText] = useState('')
  const [jobId, setJobId] = useState<string | null>(null)
  const [anyway, setAnyway] = useState(false)
  const started = useRef(false)
  const endRef = useRef<HTMLDivElement>(null)
  const repair = existing ? { name: existing.name } : null

  const chat = useMutation({
    mutationFn: (msgs: DraftChatMessage[]) => api.sandboxSetupChat(repo, { messages: msgs, draft: wire(draft), repair }),
    onSuccess: (res, msgs) => {
      setMessages([...msgs, { role: 'assistant', content: res.reply }])
      setDraft(res.draft)
      setReady(res.ready)
      setJobId(null) // a corrected draft needs a new proof
      setAnyway(false)
    },
  })
  const start = useMutation({
    mutationFn: () => api.sandboxSetupProof(repo, wire(draft)),
    onSuccess: (job) => { setJobId(job.id); qc.setQueryData(qk.sandboxProof(repo, job.id), job) },
  })
  const proof = useQuery({
    queryKey: qk.sandboxProof(repo, jobId ?? ''),
    queryFn: () => api.getSandboxSetupProof(repo, jobId ?? ''),
    enabled: !!jobId,
    refetchInterval: (q) => (q.state.data?.state === 'running' ? 1000 : false),
  })
  const job = jobId ? proof.data : undefined
  const apply = useMutation({
    mutationFn: (overwrite: boolean) => api.sandboxSetupApply(repo, wire(draft), overwrite),
    onSuccess: () => {
      setStage('done')
      void qc.invalidateQueries({ queryKey: qk.sandboxes(repo) })
      void qc.invalidateQueries({ queryKey: qk.settings(repo) })
    },
  })

  const begin = () => {
    if (started.current) return
    started.current = true
    const first: DraftChatMessage[] = existing?.mode === 'repair' && existing.failure
      ? [{ role: 'user', content: `Repair this sandbox. Its last failure:\n${existing.failure}` }]
      : []
    setMessages(first)
    chat.mutate(first)
  }
  useEffect(() => {
    if (open && stage === 'explore') begin()
    // eslint-disable-next-line react-hooks/exhaustive-deps -- start once per open
  }, [open, stage])
  useEffect(() => { endRef.current?.scrollIntoView?.({ block: 'end' }) }, [messages, chat.isPending])

  const send = () => {
    const t = text.trim()
    if (!t || chat.isPending) return
    const next: DraftChatMessage[] = [...messages, { role: 'user', content: t }]
    setMessages(next)
    setText('')
    chat.mutate(next)
  }
  const running = start.isPending || job?.state === 'running'
  const passed = job?.state === 'passed'
  const exists = apply.error instanceof HttpError && apply.error.status === 409 && /already exists/.test(apply.error.message)
  const nameOk = NAME_RE.test(draft.name)
  const [hostOpen, setHostOpen] = useState(false)
  const ssh = draft.kind === 'ssh'
  const sshBad = ssh && !sshReady(draft.ssh)
  const editHost = (next: SandboxDraft['ssh']) => { if (sshBad) setHostOpen(true); setDraft({ ...draft, ssh: next }); setJobId(null); setAnyway(false) }

  // An existing sandbox is always applied over its files; a new one only after a 409.
  const overwrite = exists || !!existing
  useEffect(() => { if (job?.state === 'failed') setHostOpen(true) }, [job?.state])
  const [confirmClose, setConfirmClose] = useState(false)
  const close = (o: boolean) => {
    if (!o && (apply.isPending || running)) return
    if (!o && (stage === 'explore' || stage === 'review') && (messages.length > 0 || chat.isPending)) { setConfirmClose(true); return }
    onOpenChange(o)
  }

  const composer = (
    <div className="flex items-end gap-2">
      <Textarea
        data-testid="sandbox-wizard-input"
        aria-label="Correct the draft"
        rows={2}
        value={text}
        placeholder={'Correct the draft, e.g. "the app listens on 8080" (never paste secret values)'}
        readOnly={chat.isPending}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key !== 'Enter' || e.shiftKey || e.nativeEvent.isComposing) return
          if (typeof window.matchMedia === 'function' && window.matchMedia('(pointer: coarse)').matches) return
          e.preventDefault()
          send()
        }}
        className="min-h-0 flex-1 resize-none"
      />
      <Button type="button" size="icon" aria-label="Send" className="max-md:size-11" disabled={!text.trim() || chat.isPending} onClick={send}>
        <SendIcon aria-hidden />
      </Button>
    </div>
  )

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent data-testid="sandbox-wizard" className="flex max-h-[92dvh] w-full max-w-[calc(100%-1rem)] flex-col gap-3 overflow-hidden sm:max-w-4xl">
        <DialogHeader>
          <DialogTitle>{existing ? (existing.mode === 'repair' ? `Repair sandbox ${existing.name}` : `Edit sandbox ${existing.name}`) : 'Add a sandbox'}</DialogTitle>
          <DialogDescription>
            A sandbox is where a commit is tried before production. The wizard reads your code and drafts it, mifal proves it, and nothing is written until you apply.
          </DialogDescription>
        </DialogHeader>

        {stage === 'kind' ? (
          <div data-testid="sandbox-wizard-kind" className="min-h-0 flex-1 space-y-3 overflow-y-auto">
            <p className="text-sm font-medium">Where does the sandbox run?</p>
            <div role="radiogroup" aria-label="Local or SSH" className="grid gap-2 sm:grid-cols-2">
              {KINDS.map(([k, label, hint], idx) => (
                <button
                  key={k} type="button" role="radio" aria-checked={draft.kind === k} data-testid={`sandbox-kind-${k}`}
                  tabIndex={draft.kind === k ? 0 : -1}
                  ref={kindKeys.ref(idx)} onKeyDown={kindKeys.onKeyDown(idx)}
                  onClick={() => pickKind(k)}
                  className={cn('rounded-lg border p-3 text-left text-sm ', draft.kind === k ? 'border-primary bg-primary/5 ring-1 ring-primary' : 'hover:bg-muted/50')}
                >
                  <span className="block font-medium">{label}</span>
                  <span className="text-xs text-muted-foreground">{hint}</span>
                </button>
              ))}
            </div>
            {ssh ? <SandboxSshFields repo={repo} value={draft.ssh ?? EMPTY_SSH} onChange={(next) => setDraft({ ...draft, ssh: next })} template={draft.template} /> : null}
            <label className="block space-y-1 text-xs font-medium">
              Name
              <Input aria-label="Sandbox name" value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} className="font-mono" />
              {nameOk ? null : <span role="alert" className="block text-status-fail-text">Lowercase letters, digits and dashes, up to 40.</span>}
            </label>
          </div>
        ) : null}

        {stage === 'explore' ? (
          <div className="grid min-h-0 flex-1 gap-3 overflow-y-auto md:grid-cols-[1fr_18rem]">
            <div className="flex min-h-[16rem] min-w-0 flex-col gap-2">
              <div data-testid="sandbox-wizard-messages" role="log" aria-live="polite" aria-label="Conversation" className="flex-1 space-y-2 overflow-y-auto rounded-lg border p-2.5">
                {messages.map((m, i) => (
                  <div key={i} data-role={m.role} className={cn('flex', m.role === 'user' ? 'justify-end' : 'justify-start')}>
                    <p className={cn('max-w-[90%] whitespace-pre-wrap break-words rounded-xl px-3 py-2 text-sm', m.role === 'user' ? 'bg-primary text-primary-foreground' : 'bg-muted')}>{m.content}</p>
                  </div>
                ))}
                {chat.isPending ? (
                  <p data-testid="sandbox-wizard-thinking" role="status" className="flex items-center gap-2 text-xs text-muted-foreground">
                    <LoaderCircleIcon className="size-3.5 animate-spin" aria-hidden />
                    {messages.length === 0 ? 'Exploring the repository…' : 'Thinking…'}
                  </p>
                ) : null}
                {chat.isError ? (
                  <div role="alert" data-testid="sandbox-wizard-error" className="flex items-start gap-2 text-xs">
                    <CircleXIcon className="mt-0.5 size-4 shrink-0 text-status-fail-text" aria-hidden />
                    <div className="min-w-0">
                      <p className="font-medium">The wizard could not answer</p>
                      <p className="break-words text-muted-foreground">{(chat.error as Error).message}</p>
                      <Button type="button" variant="outline" size="sm" className="mt-1.5 max-md:h-11" onClick={() => chat.mutate(messages)}>Try again</Button>
                    </div>
                  </div>
                ) : null}
                <div ref={endRef} />
              </div>
              {composer}
            </div>
            <div className="min-w-0 space-y-3 rounded-lg border bg-muted/30 p-3 md:overflow-y-auto">
              {existing ? (
                <p data-testid="sandbox-wizard-overwrite-note" className="text-xs text-muted-foreground">
                  Apply overwrites this sandbox’s files and keeps its data folder.
                </p>
              ) : null}
              <Reasons draft={draft} />
            </div>
          </div>
        ) : null}

        {stage === 'review' ? (
          <div className="min-h-0 flex-1 space-y-3 overflow-y-auto">
            <div className="grid gap-3 md:grid-cols-2">
              <div className="min-w-0 space-y-3">
                <DraftView draft={draft} />
                {ssh ? (
                  <details data-testid="sandbox-wizard-host" className="rounded-lg border text-xs" open={hostOpen || sshBad} onToggle={(e) => setHostOpen(e.currentTarget.open)}>
                    <summary className="cursor-pointer px-3 py-2 font-medium">Host details</summary>
                    <div className="border-t p-2"><SandboxSshFields repo={repo} value={draft.ssh ?? EMPTY_SSH} onChange={editHost} template={draft.template} /></div>
                  </details>
                ) : null}
              </div>
              <div data-testid="sandbox-wizard-proof" className="min-w-0 space-y-2">
                <p className="text-sm font-medium">Proof</p>
                <ProofView job={job} pending={start.isPending} error={(start.error as Error | null) ?? null} />
                <Button type="button" variant="outline" className="max-md:h-11" disabled={running || chat.isPending || sshBad || !nameOk} onClick={() => start.mutate()} data-testid="sandbox-wizard-prove">
                  {running ? <LoaderCircleIcon className="animate-spin" aria-hidden /> : null}
                  {job ? 'Run the proof again' : 'Run the proof'}
                </Button>
              </div>
            </div>
            {composer}
            {chat.isPending ? <p role="status" className="text-xs text-muted-foreground">Redrafting…</p> : null}
            {chat.isError ? <p role="alert" className="text-xs text-status-fail-text break-words">{(chat.error as Error).message}</p> : null}
            {!passed ? (
              <label className="flex items-center gap-2 text-xs max-md:min-h-11">
                <input type="checkbox" checked={anyway} onChange={(e) => setAnyway(e.target.checked)} data-testid="sandbox-wizard-anyway" />
                Apply without a passing proof
              </label>
            ) : null}
            {apply.isError ? (
              <p role="alert" data-testid="sandbox-wizard-apply-error" className="text-xs break-words">
                {exists ? `Sandbox ${draft.name} already exists. Overwrite its files? Its data folder is kept.` : (apply.error as Error).message}
              </p>
            ) : null}
          </div>
        ) : null}

        {stage === 'done' ? (
          <div data-testid="sandbox-wizard-done" className="min-h-0 flex-1 space-y-2 overflow-y-auto text-sm">
            <p className="flex items-center gap-2 font-medium"><CircleCheckIcon className="size-4 text-status-ok-text" aria-hidden />Sandbox {draft.name} saved{apply.data?.default ? ' and set as the default' : ''}</p>
            <ul className="list-disc pl-5 text-xs text-muted-foreground">
              {(apply.data?.written ?? []).map((w) => <li key={w} className="font-mono">{w}</li>)}
              <li>env_allow: {(apply.data?.env_allow ?? []).join(', ') || 'unchanged'}</li>
            </ul>
            {draft.env.length ? (
              <p data-testid="sandbox-wizard-env-note" className="text-xs">
                Put the values of <span className="font-mono">{draft.env.join(', ')}</span> in the repo’s <code className="font-mono">.env</code>. Only the names were saved.
              </p>
            ) : null}
          </div>
        ) : null}

        <DialogFooter className="max-md:flex-col-reverse">
          {stage === 'kind' ? (
            <>
              <Button type="button" variant="outline" className="max-md:h-11" onClick={() => close(false)}>Cancel</Button>
              <DisabledReason reason={!nameOk ? 'Give the sandbox a name first: lowercase letters, digits and dashes, up to 40.' : sshBad ? 'Fill in the SSH host details first.' : null}>
                <Button type="button" className="max-md:h-11" disabled={!nameOk || sshBad} onClick={() => setStage('explore')} data-testid="sandbox-wizard-next">Explore the repo</Button>
              </DisabledReason>
            </>
          ) : null}
          {stage === 'explore' ? (
            <>
              <Button type="button" variant="outline" className="max-md:h-11" onClick={() => close(false)}>Cancel</Button>
              <Button type="button" className="max-md:h-11" disabled={chat.isPending || (!ready && messages.length < 1)} onClick={() => setStage('review')} data-testid="sandbox-wizard-review">
                Review the draft
              </Button>
            </>
          ) : null}
          {stage === 'review' ? (
            <>
              <Button type="button" variant="outline" className="max-md:h-11" disabled={apply.isPending || running} onClick={() => { apply.reset(); setStage('explore') }}>Back</Button>
              <Button
                type="button" className="max-md:h-11" data-testid="sandbox-wizard-apply"
                disabled={apply.isPending || running || chat.isPending || !nameOk || sshBad || !(passed || anyway)}
                onClick={() => apply.mutate(overwrite)}
              >
                {apply.isPending ? <LoaderCircleIcon className="animate-spin" aria-hidden /> : null}
                {overwrite ? 'Overwrite and apply' : 'Apply'}
              </Button>
            </>
          ) : null}
          {stage === 'done' ? <Button type="button" className="max-md:h-11" onClick={() => onOpenChange(false)} data-testid="sandbox-wizard-close">Done</Button> : null}
        </DialogFooter>
      </DialogContent>
      <AlertDialog open={confirmClose} onOpenChange={setConfirmClose}>
        <AlertDialogContent data-testid="sandbox-wizard-discard">
          <AlertDialogHeader>
            <AlertDialogTitle>Discard this draft?</AlertDialogTitle>
            <AlertDialogDescription>
              {chat.isPending
                ? 'The agent is still exploring the repository. Closing now wastes the run (up to 12 turns, about $0.50) and discards the draft.'
                : 'Closing the wizard discards this draft. Nothing has been written.'}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel className="max-md:h-11">Keep editing</AlertDialogCancel>
            <AlertDialogAction variant="destructive" className="max-md:h-11" onClick={() => { setConfirmClose(false); onOpenChange(false) }}>Discard</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Dialog>
  )
}
