// The one shared "connect this browser" question (docs/security.md). A write that the server refuses with 401
// `owner_key_needed` / `owner_key_wrong` waits here; the dialog (features/owner/ConnectDialog) answers it, and the
// request is sent once more. Closing the dialog rejects the waiting writes, so the board rolls back as it does today.

type Waiter = { resolve: () => void; reject: (e: Error) => void }

let waiters: Waiter[] = []
const listeners = new Set<() => void>()
const CHANNEL = 'mifal-owner'

const notify = () => listeners.forEach((l) => l())

export const subscribeConnectPrompt = (fn: () => void) => {
  listeners.add(fn)
  return () => { listeners.delete(fn) }
}
export const connectPromptOpen = () => waiters.length > 0

/** Wait until this browser is connected. Every caller shares the one dialog; rejects when the person closes it. */
export function askToConnect(): Promise<void> {
  return new Promise<void>((resolve, reject) => {
    waiters.push({ resolve, reject })
    notify()
  })
}

/** This browser is connected: send every waiting write again. Other tabs hear it too. */
export function markConnected(broadcast = true) {
  const done = waiters
  waiters = []
  done.forEach((w) => w.resolve())
  notify()
  if (broadcast && typeof BroadcastChannel !== 'undefined') {
    const ch = new BroadcastChannel(CHANNEL)
    ch.postMessage('connected')
    ch.close()
  }
}

export function cancelConnect() {
  const done = waiters
  waiters = []
  done.forEach((w) => w.reject(new Error('not connected')))
  notify()
}

if (typeof BroadcastChannel !== 'undefined') {
  const ch = new BroadcastChannel(CHANNEL)
  ch.onmessage = () => { if (waiters.length) markConnected(false) }
}

/** The 401 body says the write needs the owner (not some other 401). */
export async function needsOwner(res: Response): Promise<boolean> {
  if (res.status !== 401) return false
  try {
    const j = (await res.clone().json()) as { reason?: string }
    return j.reason === 'owner_key_needed' || j.reason === 'owner_key_wrong'
  } catch {
    return false
  }
}
