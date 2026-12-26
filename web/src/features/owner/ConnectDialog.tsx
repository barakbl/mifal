// "Connect this browser": the one question a gate asks when this browser has no owner session (docs/security.md).
// It is shared by every write that waits (lib/owner-connect.ts). The person runs `mifal open` and opens the link, or
// pastes the link or its code here.
import { useEffect, useState, useSyncExternalStore } from 'react'
import { ConfirmSheet } from '@/components/confirm-sheet'
import { Input } from '@/components/ui/input'
import { api } from '@/lib/api/client'
import { cancelConnect, connectPromptOpen, markConnected, subscribeConnectPrompt } from '@/lib/owner-connect'

/** The code of what was pasted: a whole link (`…/connect#code`) or the bare code. */
export function codeOf(text: string): string {
  const t = text.trim()
  const hash = t.lastIndexOf('#')
  return hash >= 0 ? t.slice(hash + 1) : t
}

export const isLocalHost = (host: string) => ['localhost', '127.0.0.1', '[::1]', '::1'].includes(host)

export function ConnectDialog() {
  const open = useSyncExternalStore(subscribeConnectPrompt, connectPromptOpen)
  const [text, setText] = useState('')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [localUrl, setLocalUrl] = useState<string | null>(null)

  // another tab or the `mifal open` link may have connected this browser already: look when the window gets focus
  useEffect(() => {
    if (!open) return
    setText('')
    setError(null)
    const check = () => {
      api.getOwner().then((o) => {
        setLocalUrl(o.local_url)
        if (o.state !== 'not_connected') markConnected()
      }, () => {})
    }
    check()
    window.addEventListener('focus', check)
    return () => window.removeEventListener('focus', check)
  }, [open])

  const remote = !isLocalHost(window.location.hostname)
  const connect = async () => {
    setPending(true)
    setError(null)
    try {
      await api.connectOwner(codeOf(text))
      markConnected()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setPending(false)
    }
  }
  return (
    <ConfirmSheet
      open={open}
      title="Connect this browser"
      description={
        remote
          ? <>Only the owner can do this. On the computer that runs mifal, open {localUrl ? <code>{localUrl}</code> : 'the local address'}, or run <code>mifal open</code> there and paste the link here.</>
          : <>Only the owner can do this. Run <code>mifal open</code> in a terminal and open the link it prints (it works once, for 5 minutes), or paste the link here.</>
      }
      confirmLabel="Connect" pendingLabel="Connecting…" pending={pending} confirmDisabled={!codeOf(text)}
      testId="connect-dialog" confirmTestId="connect-confirm" cancelTestId="connect-cancel"
      onConfirm={connect} onCancel={cancelConnect}
    >
      <div className="grid gap-1.5">
        <label htmlFor="connect-code" className="text-sm font-medium">Link or code</label>
        <Input
          id="connect-code" value={text} autoComplete="off" spellCheck={false} placeholder="http://127.0.0.1:4995/connect#…"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && codeOf(text) && !pending) void connect() }}
          data-testid="connect-input" aria-invalid={error ? true : undefined}
        />
        {error && <p role="alert" className="text-sm text-status-fail-text" data-testid="connect-error">{error}</p>}
      </div>
    </ConfirmSheet>
  )
}
