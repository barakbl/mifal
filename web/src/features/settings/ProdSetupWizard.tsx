import { useEffect, useRef, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { CircleCheckIcon, CircleDashedIcon, CircleXIcon, LoaderCircleIcon, SendIcon, SkipForwardIcon } from 'lucide-react'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter,
  AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Textarea } from '@/components/ui/textarea'
import { api, HttpError, qk } from '@/lib/api/client'
import type { DraftChatMessage, ProdSetupItem, ProdSetupSettings } from '@/lib/api/types'
import { cn } from '@/lib/utils'

const EMPTY: ProdSetupSettings = {
  url: '', toggles_base: '', admin_token_env: null, smoke_token_env: null, deploy_timeout_s: 600, logs: null,
  env_names: [], write_deploy_script: true,
}

type Stage = 'chat' | 'summary' | 'done'

function ItemIcon({ status }: { status: ProdSetupItem['status'] }) {
  if (status === 'answered') return <CircleCheckIcon className="mt-0.5 size-4 shrink-0 text-status-ok-text" role="img" aria-label="answered" />
  if (status === 'skipped') return <SkipForwardIcon className="mt-0.5 size-4 shrink-0 text-muted-foreground" role="img" aria-label="skipped" />
  return <CircleDashedIcon className="mt-0.5 size-4 shrink-0 text-status-warn-text" role="img" aria-label="needed" />
}

function Checklist({ items }: { items: ProdSetupItem[] }) {
  return (
    <div data-testid="prod-wizard-items" className="space-y-2">
      <p className="text-xs font-medium">What the wizard found</p>
      {items.length === 0 ? (
        <p className="text-xs text-muted-foreground">Exploring the repository…</p>
      ) : (
        <ul className="space-y-2">
          {items.map((i) => (
            <li key={i.key} data-testid="prod-wizard-item" data-status={i.status} className="flex items-start gap-2">
              <ItemIcon status={i.status} />
              <div className="min-w-0 text-xs">
                <p className="font-medium break-words">{i.label}</p>
                {i.why ? <p className="text-muted-foreground break-words">{i.why}</p> : null}
                {i.status === 'needed' && i.how_to ? <p className="mt-0.5 whitespace-pre-wrap break-words">{i.how_to}</p> : null}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function summaryRows(s: ProdSetupSettings): [string, string][] {
  const rows: [string, string][] = [
    ['URL', s.url], ['Toggles API', s.toggles_base], ['Admin token variable', s.admin_token_env ?? ''],
    ['Smoke token variable', s.smoke_token_env ?? ''], ['Deploy timeout', `${s.deploy_timeout_s}s`], ['Logs command (runs in a shell with your allowed variables)', s.logs ?? ''],
    ['Other variables', s.env_names.join(', ')],
  ]
  return rows
}

function Summary({ settings }: { settings: ProdSetupSettings }) {
  const names = [...new Set([settings.admin_token_env, settings.smoke_token_env, ...settings.env_names].filter((n): n is string => !!n))]
  return (
    <div data-testid="prod-wizard-summary" className="space-y-3">
      <p className="text-sm font-medium">Final settings</p>
      <dl className="divide-y rounded-lg border text-xs">
        {summaryRows(settings).map(([k, v]) => (
          <div key={k} className="grid grid-cols-[8rem_1fr] gap-2 px-3 py-2 sm:grid-cols-[11rem_1fr]">
            <dt className="text-muted-foreground">{k}</dt>
            <dd className="min-w-0 break-words font-mono">{v || <span className="font-sans text-muted-foreground">not set</span>}</dd>
          </div>
        ))}
      </dl>
      <div className="space-y-1 text-xs text-muted-foreground">
        <p>Applying writes <code className="font-mono">.mifal/prod/prod.yaml</code>{settings.write_deploy_script ? ', copies the example ' : ''}
          {settings.write_deploy_script ? <code className="font-mono">deploy.sh</code> : null}
          {settings.write_deploy_script ? ' (an existing one is kept)' : ''} and adds {names.length ? names.join(', ') : 'no names'} to the repo’s <code className="font-mono">env_allow</code>.</p>
        <p>Only variable names are saved. Put the values in the repo’s <code className="font-mono">.env</code>.</p>
      </div>
    </div>
  )
}

export function ProdSetupWizard({ repo, open, onOpenChange }: { repo: string; open: boolean; onOpenChange: (open: boolean) => void }) {
  const qc = useQueryClient()
  const [stage, setStage] = useState<Stage>('chat')
  const [messages, setMessages] = useState<DraftChatMessage[]>([])
  const [items, setItems] = useState<ProdSetupItem[]>([])
  const [settings, setSettings] = useState<ProdSetupSettings>(EMPTY)
  const [ready, setReady] = useState(false)
  const [draft, setDraft] = useState('')
  const started = useRef(false)
  const endRef = useRef<HTMLDivElement>(null)

  const chat = useMutation({
    mutationFn: (msgs: DraftChatMessage[]) => api.prodSetupChat(repo, { messages: msgs, settings }),
    onSuccess: (res, msgs) => {
      setMessages([...msgs, { role: 'assistant', content: res.reply }])
      setItems(res.items)
      setSettings(res.settings)
      setReady(res.ready)
    },
  })
  const apply = useMutation({
    mutationFn: (overwrite: boolean) => api.prodSetupApply(repo, { settings, overwrite }),
    onSuccess: () => {
      setStage('done')
      void qc.invalidateQueries({ queryKey: qk.prod(repo) })
      void qc.invalidateQueries({ queryKey: qk.settings(repo) })
    },
  })

  useEffect(() => {
    if (open && !started.current) {
      started.current = true
      chat.mutate([])
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- start once per open
  }, [open])
  useEffect(() => { endRef.current?.scrollIntoView?.({ block: 'end' }) }, [messages, chat.isPending])

  const send = () => {
    const text = draft.trim()
    if (!text || chat.isPending) return
    const next: DraftChatMessage[] = [...messages, { role: 'user', content: text }]
    setMessages(next)
    setDraft('')
    chat.mutate(next)
  }
  const canReview = ready || !!settings.url
  const retry = () => chat.mutate(messages)
  const exists = apply.error instanceof HttpError && apply.error.status === 409

  const [confirmClose, setConfirmClose] = useState(false)
  const close = (o: boolean) => {
    if (!o && apply.isPending) return
    if (!o && stage === 'chat' && messages.length > 1) { setConfirmClose(true); return }
    onOpenChange(o)
  }

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent
        data-testid="prod-wizard"
        className="flex max-h-[92dvh] w-full max-w-[calc(100%-1rem)] flex-col gap-3 overflow-hidden sm:max-w-3xl"
      >
        <DialogHeader>
          <DialogTitle>Set up production</DialogTitle>
          <DialogDescription>
            The wizard reads your code to see what production needs, explains each setting and saves your answers. Nothing is written until you apply.
          </DialogDescription>
        </DialogHeader>

        {stage === 'chat' ? (
          <div className="grid min-h-0 flex-1 gap-3 overflow-y-auto md:grid-cols-[1fr_16rem]">
            <div className="flex min-h-[16rem] min-w-0 flex-col gap-2">
              <div data-testid="prod-wizard-messages" role="log" aria-live="polite" aria-label="Conversation" className="flex-1 space-y-2 overflow-y-auto rounded-lg border p-2.5">
                {messages.map((m, i) => (
                  <div key={i} data-role={m.role} className={cn('flex', m.role === 'user' ? 'justify-end' : 'justify-start')}>
                    <p
                      className={cn(
                        'max-w-[90%] whitespace-pre-wrap break-words rounded-xl px-3 py-2 text-sm',
                        m.role === 'user' ? 'bg-primary text-primary-foreground' : 'bg-muted',
                      )}
                    >
                      {m.content}
                    </p>
                  </div>
                ))}
                {chat.isPending ? (
                  <p data-testid="prod-wizard-thinking" role="status" className="flex items-center gap-2 text-xs text-muted-foreground">
                    <LoaderCircleIcon className="size-3.5 animate-spin" aria-hidden />
                    {messages.length === 0 ? 'Exploring the repository…' : 'Thinking…'}
                  </p>
                ) : null}
                {chat.isError ? (
                  <div role="alert" data-testid="prod-wizard-error" className="flex items-start gap-2 text-xs">
                    <CircleXIcon className="mt-0.5 size-4 shrink-0 text-status-fail-text" aria-hidden />
                    <div className="min-w-0">
                      <p className="font-medium">The wizard could not answer</p>
                      <p className="break-words text-muted-foreground">{(chat.error as Error).message}</p>
                      <Button type="button" variant="outline" size="sm" className="mt-1.5 max-md:h-11" onClick={retry}>Try again</Button>
                    </div>
                  </div>
                ) : null}
                <div ref={endRef} />
              </div>
              <div className="flex items-end gap-2">
                <Textarea
                  data-testid="prod-wizard-input"
                  aria-label="Your answer"
                  rows={2}
                  value={draft}
                  placeholder="Answer here (never paste secret values)"
                  readOnly={chat.isPending}
                  onChange={(e) => setDraft(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key !== 'Enter' || e.shiftKey || e.nativeEvent.isComposing) return
                    // Touch keyboards have no Shift+Enter: let Enter add a newline and use the Send button.
                    if (typeof window.matchMedia === 'function' && window.matchMedia('(pointer: coarse)').matches) return
                    e.preventDefault()
                    send()
                  }}
                  className="min-h-0 flex-1 resize-none"
                />
                <Button type="button" size="icon" aria-label="Send" className="max-md:size-11" disabled={!draft.trim() || chat.isPending} onClick={send}>
                  <SendIcon aria-hidden />
                </Button>
              </div>
            </div>
            <div className="min-w-0 rounded-lg border bg-muted/30 p-3 md:overflow-y-auto"><Checklist items={items} /></div>
          </div>
        ) : null}

        {stage === 'summary' ? (
          <div className="min-h-0 flex-1 space-y-3 overflow-y-auto">
            <Summary settings={settings} />
            {apply.isError ? (
              <div role="alert" data-testid="prod-wizard-apply-error" className="flex items-start gap-2 text-xs">
                <CircleXIcon className="mt-0.5 size-4 shrink-0 text-status-fail-text" aria-hidden />
                <p className="min-w-0 break-words">
                  {exists ? 'prod.yaml already exists. Overwrite its values? Other keys in it are kept.' : (apply.error as Error).message}
                </p>
              </div>
            ) : null}
          </div>
        ) : null}

        {stage === 'done' ? (
          <div data-testid="prod-wizard-done" className="min-h-0 flex-1 space-y-2 overflow-y-auto text-sm">
            <p className="flex items-center gap-2 font-medium"><CircleCheckIcon className="size-4 text-status-ok-text" aria-hidden />Production settings saved</p>
            <ul className="list-disc pl-5 text-xs text-muted-foreground">
              {(apply.data?.written ?? []).map((w) => <li key={w} className="font-mono">{w}</li>)}
              <li>env_allow: {(apply.data?.env_allow ?? []).join(', ') || 'unchanged'}</li>
            </ul>
            <p className="text-xs text-muted-foreground">Put the token values in the repo’s <code className="font-mono">.env</code>, edit <code className="font-mono">deploy.sh</code> for your host, then press Re-check.</p>
          </div>
        ) : null}

        <DialogFooter className="max-md:flex-col-reverse">
          {stage === 'chat' && !canReview ? (
            <p data-testid="prod-wizard-review-hint" className="text-xs text-muted-foreground sm:mr-auto sm:self-center">Answer the open items (at least the URL) to review the settings.</p>
          ) : null}
          {stage === 'summary' && !settings.url ? (
            <p data-testid="prod-wizard-apply-hint" className="text-xs text-status-warn-text sm:mr-auto sm:self-center">The URL is required. Go back and give it in the chat.</p>
          ) : null}
          {stage === 'chat' ? (
            <>
              <Button type="button" variant="outline" className="max-md:h-11" onClick={() => close(false)}>Cancel</Button>
              <Button type="button" className="max-md:h-11" disabled={!canReview || chat.isPending} onClick={() => setStage('summary')} data-testid="prod-wizard-review">
                Review settings
              </Button>
            </>
          ) : null}
          {stage === 'summary' ? (
            <>
              <Button type="button" variant="outline" className="max-md:h-11" disabled={apply.isPending} onClick={() => { apply.reset(); setStage('chat') }}>Back</Button>
              <Button type="button" className="max-md:h-11" disabled={apply.isPending || !settings.url} onClick={() => apply.mutate(exists)} data-testid="prod-wizard-apply">
                {apply.isPending ? <LoaderCircleIcon className="animate-spin" aria-hidden /> : null}
                {exists ? 'Overwrite and apply' : 'Apply'}
              </Button>
            </>
          ) : null}
          {stage === 'done' ? (
            <Button type="button" className="max-md:h-11" onClick={() => onOpenChange(false)} data-testid="prod-wizard-close">Done</Button>
          ) : null}
        </DialogFooter>
      </DialogContent>
      <AlertDialog open={confirmClose} onOpenChange={setConfirmClose}>
        <AlertDialogContent data-testid="prod-wizard-discard">
          <AlertDialogHeader>
            <AlertDialogTitle>Discard conversation?</AlertDialogTitle>
            <AlertDialogDescription>Closing the wizard discards this conversation. Nothing has been written.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel className="max-md:h-11">Keep chatting</AlertDialogCancel>
            <AlertDialogAction variant="destructive" className="max-md:h-11" onClick={() => { setConfirmClose(false); onOpenChange(false) }}>Discard</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Dialog>
  )
}
