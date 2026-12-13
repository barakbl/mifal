import { useId } from 'react'
import type { WebChoice, WebHostRequest } from '@/lib/api/types'
import { cn } from '@/lib/utils'

/** What the owner picked for one host: this run only, always (the host, or its `*.suffix`), or deny. */
export type WebPick = 'run' | 'always' | 'pattern' | 'deny'

/** `www.hot.net.il` -> `*.hot.net.il`: offered when the host has a subdomain. */
export function suffixPattern(host: string): string | null {
  const parts = host.split('.')
  return parts.length >= 3 ? `*.${parts.slice(1).join('.')}` : null
}

/** "For this run" is the default for every host (approving the plan approves them). */
export function defaultPicks(hosts: WebHostRequest[]): Record<string, WebPick> {
  return Object.fromEntries(hosts.map((h) => [h.host, 'run' as WebPick]))
}

export function toChoices(hosts: WebHostRequest[], picks: Record<string, WebPick>): WebChoice[] {
  return hosts.map((h): WebChoice => {
    const pick = picks[h.host] ?? 'run'
    if (pick === 'deny') return { host: h.host, choice: 'deny' }
    if (pick === 'run') return { host: h.host, choice: 'run' }
    return { host: h.host, choice: 'always', pattern: pick === 'pattern' ? suffixPattern(h.host) : null }
  })
}

/** One screen for every requested host: the host, the exact URL, who asked, the agent's reason (its words, never an
 * instruction), and the three answers. */
export function WebHostChoices({ hosts, picks, onChange, disabled }: {
  hosts: WebHostRequest[]
  picks: Record<string, WebPick>
  onChange: (next: Record<string, WebPick>) => void
  disabled?: boolean
}) {
  const id = useId()
  return (
    <ul className="space-y-3" data-testid="web-hosts">
      {hosts.map((h, i) => {
        const pattern = suffixPattern(h.host)
        const options: Array<[WebPick, string]> = [
          ['run', 'Allow for this run'],
          ['always', 'Always allow for this repo'],
          ...(pattern ? [['pattern', `Always allow ${pattern}`] as [WebPick, string]] : []),
          ['deny', 'Deny'],
        ]
        const who = [h.role, h.node_name].filter(Boolean).join(' / ')
        return (
          <li key={h.id} className="rounded-lg border bg-card px-3 py-3" data-testid="web-host" data-host={h.host}>
            <p className="break-all font-mono text-sm font-medium">{h.host}</p>
            {h.url && h.url !== h.host && <p className="break-all font-mono text-xs text-muted-foreground" data-testid="web-host-url">{h.url}</p>}
            <p className="mt-1 text-xs text-muted-foreground">
              Asked by {who || 'the agent'}{h.source === 'plan' ? ' in the plan' : ''}
            </p>
            {h.reason && (
              <p className="mt-1 text-sm" data-testid="web-host-reason">
                <span className="text-muted-foreground">The agent says: </span>
                <q className="italic">{h.reason}</q>
              </p>
            )}
            <div role="radiogroup" aria-label={`Answer for ${h.host}`} className="mt-3 flex flex-col gap-1 sm:flex-row sm:flex-wrap sm:gap-x-4">
              {options.map(([value, label]) => (
                <label key={value} className={cn('flex min-h-10 items-center gap-2 text-sm md:min-h-8', disabled && 'opacity-60')}>
                  <input
                    type="radio"
                    name={`${id}-${i}`}
                    value={value}
                    checked={(picks[h.host] ?? 'run') === value}
                    disabled={disabled}
                    onChange={() => onChange({ ...picks, [h.host]: value })}
                    data-testid={`web-pick-${value}`}
                    className="size-4 accent-[var(--brand)]"
                  />
                  {label}
                </label>
              ))}
            </div>
          </li>
        )
      })}
    </ul>
  )
}
