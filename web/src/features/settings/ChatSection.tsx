import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Switch } from '@/components/ui/switch'
import { cn } from '@/lib/utils'
import { api, qk } from '@/lib/api/client'
import type { ChatServiceState, ChatServiceStatus } from '@/lib/api/types'
import { describedBy, SettingRow, useFieldIds } from './fields'
import { CHAT_NOTIFY, type FormValues } from './forms'
import { SectionCard } from './layout'

const STATE_LABEL: Record<ChatServiceState, string> = {
  disabled: 'Off',
  running: 'Connected',
  missing_token: 'Token missing',
  error: 'Error',
}

function StateBadge({ state }: { state: ChatServiceState }) {
  return (
    <Badge
      variant={state === 'running' ? 'default' : state === 'disabled' ? 'secondary' : 'destructive'}
      className="h-5"
      data-testid="chat-state"
      data-state={state}
    >
      {STATE_LABEL[state]}
    </Badge>
  )
}

/** "3 min" / "2 h 5 min": how long ago an ISO time was. */
function since(iso: string, now = Date.now()): string {
  const min = Math.max(0, Math.round((now - new Date(iso).getTime()) / 60000))
  if (min < 1) return 'under a minute'
  if (min < 60) return `${min} min`
  return `${Math.floor(min / 60)} h ${min % 60} min`
}

function hints(s: ChatServiceStatus | undefined, tokenEnv: string, allowedEnv: string, envFile: string) {
  return (
    <ul data-testid="chat-hints" className="mt-1 list-disc space-y-0.5 pl-4">
      <li data-testid="chat-token-hint">
        Bot token (<code className="font-mono">{tokenEnv}</code>): {s ? (s.token_configured ? 'set' : 'not set') : 'checking…'}
      </li>
      <li data-testid="chat-allowed-hint">
        Allowed Telegram IDs (<code className="font-mono">{allowedEnv}</code>): {s ? (s.allowed_count === 0 ? 'none, so nobody can use the bot' : `${s.allowed_count} allowed`) : 'checking…'}
      </li>
      <li>Set them in the environment or in <code className="font-mono break-all">{envFile}</code>; saving this page, or <b>Reload &amp; test</b>, reloads them.</li>
      {s?.bot_username && (
        <li data-testid="chat-bot-username" role="status">Bot: <span className="font-mono">{s.bot_username}</span></li>
      )}
      {s?.error && (
        <li className="text-destructive" data-testid="chat-error" role="status">
          <span>{s.error.replace(/[.\s]+$/, '')}.</span>
          {s.retry_after_s ? <span> Rate limited, retrying in about {s.retry_after_s}s.</span> : null}
          {s.last_ok_at ? <span> Last worked {since(s.last_ok_at)} ago.</span> : null}
        </li>
      )}
    </ul>
  )
}

/** One "message me when…" switch: effective only while a chat service runs. */
function NotifyRow({ name, label, on, set }: { name: string; label: string; on: boolean; set: (k: string, v: string) => void }) {
  const f = useFieldIds()
  return (
    <SettingRow
      label={`Message me: ${label.toLowerCase()}`}
      htmlFor={f.id}
      descId={f.descId}
      testId={`row-${name.replace(/_/g, '-')}`}
      help={`Push ${label.toLowerCase()} to every allowed Telegram chat, with buttons to act on them. Applies while the Telegram bot is on.`}
    >
      <div className="flex min-h-10 items-center gap-2.5 py-0.5 md:min-h-9">
        <Switch
          id={f.id}
          // on a touch screen the switch itself is a 44 x 44 box: the track is painted in its content box only
          className="pointer-coarse:h-11! pointer-coarse:w-11! pointer-coarse:bg-clip-content pointer-coarse:px-[5px] pointer-coarse:py-[11.8px]"
          data-testid={`settings-${name.replace(/_/g, '-')}`}
          aria-describedby={describedBy(f.descId, true, false)}
          checked={on}
          onCheckedChange={(v) => set(name, v ? 'on' : 'off')}
        />
        <span className="text-sm text-muted-foreground">{on ? 'On' : 'Off'}</span>
      </div>
    </SettingRow>
  )
}

/** Global "Chat" section: Telegram on/off. Secrets and the allow-list stay in the env (docs/chat.md). */
export function ChatSection({ values, set }: { values: FormValues; set: (k: string, v: string) => void }) {
  const f = useFieldIds()
  const status = useQuery({ queryKey: qk.chatStatus, queryFn: api.getChatStatus, refetchInterval: 15_000 })
  const tg = status.data?.services.find((s) => s.name === 'telegram')
  const qc = useQueryClient()
  const reload = useMutation({
    mutationFn: api.reloadChat,
    onSuccess: (data) => {
      qc.setQueryData(qk.chatStatus, data)
      const t = data.services.find((x) => x.name === 'telegram')
      if (t?.state === 'error') toast.error(t.error ?? 'Telegram check failed')
      else if (t?.state === 'disabled') toast('Telegram is off. Turn it on and save first.')
      else if (t?.bot_username) toast.success(`Connected as ${t.bot_username}`)
      else toast.success('Reloaded')
    },
    onError: (e: Error) => toast.error(e.message),
  })
  const on = values.telegram_enabled === 'on'
  return (
    <SectionCard id="chat" title="Chat" description="Control mifal from a chat: pick a repo, see tasks, create and retry them. One bot for every repo.">
      <SettingRow
        label="Telegram bot"
        htmlFor={f.id}
        descId={f.descId}
        testId="row-telegram"
        badge={tg ? <StateBadge state={tg.state} /> : undefined}
        help={hints(tg, status.data?.token_env ?? 'MIFAL_TELEGRAM_BOT_TOKEN', status.data?.allowed_env ?? 'MIFAL_TELEGRAM_ALLOWED_IDS', status.data?.env_file ?? '~/.mifal/.env')}
      >
        <div className="flex min-h-10 flex-wrap items-center gap-2.5 py-0.5 md:min-h-9">
          <Switch
            id={f.id}
            data-testid="settings-telegram"
            aria-label="Telegram bot"
            aria-describedby={describedBy(f.descId, true, false)}
            checked={on}
            onCheckedChange={(v) => set('telegram_enabled', v ? 'on' : 'off')}
          />
          <span className="text-sm text-muted-foreground">{on ? 'On' : 'Off'}</span>
          <Button
            type="button" variant="outline" size="sm" className="ml-auto max-md:h-11" data-testid="chat-reload"
            disabled={reload.isPending} onClick={() => reload.mutate()}
          >
            {reload.isPending ? 'Testing…' : 'Reload & test'}
          </Button>
        </div>
      </SettingRow>
      <div role="group" aria-labelledby="chat-notify-heading" data-testid="chat-notify-group" className={cn('divide-y', !on && 'opacity-60')}>
        <p id="chat-notify-heading" className="px-4 py-2.5 text-xs font-medium text-muted-foreground sm:px-5">
          Message me when…{!on && ' (the Telegram bot is off, so these do nothing yet)'}
        </p>
        {CHAT_NOTIFY.map(([key, label]) => (
          <NotifyRow key={key} name={key} label={label} on={values[key] !== 'off'} set={set} />
        ))}
      </div>
    </SectionCard>
  )
}
