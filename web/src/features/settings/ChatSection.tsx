import { useQuery } from '@tanstack/react-query'
import { Badge } from '@/components/ui/badge'
import { Switch } from '@/components/ui/switch'
import { api, qk } from '@/lib/api/client'
import type { ChatServiceState, ChatServiceStatus } from '@/lib/api/types'
import { describedBy, SettingRow, useFieldIds } from './fields'
import type { FormValues } from './forms'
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

function hints(s: ChatServiceStatus | undefined, tokenEnv: string, allowedEnv: string, envFile: string) {
  return (
    <ul data-testid="chat-hints" className="mt-1 list-disc space-y-0.5 pl-4">
      <li data-testid="chat-token-hint">
        Bot token (<code className="font-mono">{tokenEnv}</code>): {s ? (s.token_configured ? 'set' : 'not set') : 'checking…'}
      </li>
      <li data-testid="chat-allowed-hint">
        Allowed Telegram IDs (<code className="font-mono">{allowedEnv}</code>): {s ? (s.allowed_count === 0 ? 'none, so nobody can use the bot' : `${s.allowed_count} allowed`) : 'checking…'}
      </li>
      <li>Set them in the environment or in <code className="font-mono break-all">{envFile}</code>; saving this page reloads them.</li>
      {s?.error && <li className="text-destructive">{s.error}</li>}
    </ul>
  )
}

/** Global "Chat" section: Telegram on/off. Secrets and the allow-list stay in the env (docs/chat.md). */
export function ChatSection({ values, set }: { values: FormValues; set: (k: string, v: string) => void }) {
  const f = useFieldIds()
  const status = useQuery({ queryKey: qk.chatStatus, queryFn: api.getChatStatus })
  const tg = status.data?.services.find((s) => s.name === 'telegram')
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
        <div className="flex h-10 items-center gap-2.5 md:h-9">
          <Switch
            id={f.id}
            data-testid="settings-telegram"
            aria-label="Telegram bot"
            aria-describedby={describedBy(f.descId, true, false)}
            checked={on}
            onCheckedChange={(v) => set('telegram_enabled', v ? 'on' : 'off')}
          />
          <span className="text-sm text-muted-foreground">{on ? 'On' : 'Off'}</span>
        </div>
      </SettingRow>
    </SectionCard>
  )
}
