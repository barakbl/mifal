// One live stream per browser (#1118). Chrome opens at most 6 HTTP/1.1 connections to a host, and every tab held its own
// `/api/events` stream, so with 5-6 tabs open every other request waited in the browser. Tabs of one origin now share:
// a leader, elected with the Web Locks API, holds the one EventSource and relays each event over a BroadcastChannel.
// When the leader closes, the browser hands the lock to a waiting tab, which opens the stream and asks for a refetch
// (it may have missed events). Without `navigator.locks` or `BroadcastChannel`, each tab keeps its own stream.
import { EVENTS_URL } from './client'
import type { ServerEvent } from './types'

export const LEADER_LOCK = 'mifal-events-leader'
export const RELAY_CHANNEL = 'mifal-events'

export interface StreamHandlers {
  /** An event from the stream, or relayed by the leader. */
  onEvent: (e: ServerEvent) => void
  onStatus: (connected: boolean) => void
  /** Events may have been missed (a reconnect, or this tab became the leader): refetch. */
  onResync: () => void
}

type Relay = { kind: 'event'; event: ServerEvent } | { kind: 'status'; connected: boolean } | { kind: 'hello' }

/** Open the EventSource with reconnect and backoff. `resyncFirst`: the first open also asks for a refetch. */
function openStream(h: StreamHandlers, relay: ((m: Relay) => void) | null, resyncFirst: boolean): () => void {
  let es: EventSource | null = null
  let retry = 0
  let timer: number | undefined
  let closed = false
  let first = true
  const status = (connected: boolean) => {
    h.onStatus(connected)
    relay?.({ kind: 'status', connected })
  }
  const connect = () => {
    es = new EventSource(EVENTS_URL)
    es.onopen = () => {
      if (retry > 0 || (first && resyncFirst)) h.onResync()
      first = false
      retry = 0
      status(true)
    }
    es.onmessage = (msg) => {
      try {
        const e = JSON.parse(msg.data) as ServerEvent
        h.onEvent(e)
        relay?.({ kind: 'event', event: e })
      } catch {
        /* ignore malformed */
      }
    }
    es.onerror = () => {
      status(false)
      es?.close()
      if (closed) return
      retry += 1
      timer = window.setTimeout(connect, Math.min(15_000, 500 * 2 ** Math.min(retry, 5)))
    }
  }
  connect()
  return () => {
    closed = true
    window.clearTimeout(timer)
    es?.close()
  }
}

/** Start the live stream for this tab. Returns the stop function. */
export function startSharedStream(h: StreamHandlers): () => void {
  if (typeof EventSource === 'undefined') return () => {}
  const locks = typeof navigator !== 'undefined' ? navigator.locks : undefined
  if (!locks || typeof BroadcastChannel === 'undefined') {
    const stop = openStream(h, null, false)
    return () => {
      stop()
      h.onStatus(false)
    }
  }

  const channel = new BroadcastChannel(RELAY_CHANNEL)
  let leading = false
  let stopped = false
  let closeStream: (() => void) | null = null
  let releaseLock: (() => void) | null = null
  const abort = new AbortController()
  let lastStatus = false
  const post = (m: Relay) => channel.postMessage(m)

  channel.onmessage = (ev: MessageEvent<Relay>) => {
    const m = ev.data
    if (leading || !m) return
    if (m.kind === 'event') h.onEvent(m.event)
    else if (m.kind === 'status') h.onStatus(m.connected)
  }

  const lead = (takeover: boolean) => {
    if (stopped) return undefined
    leading = true
    closeStream = openStream(
      { ...h, onStatus: (c) => { lastStatus = c; h.onStatus(c) } },
      post,
      takeover,
    )
    // a tab that opened later asks for the state of the stream
    const answer = channel.onmessage
    channel.onmessage = (ev: MessageEvent<Relay>) => {
      if (ev.data?.kind === 'hello') post({ kind: 'status', connected: lastStatus })
      else answer?.call(channel, ev)
    }
    return new Promise<void>((resolve) => {
      releaseLock = resolve
    })
  }

  void locks
    .request(LEADER_LOCK, { ifAvailable: true }, (lock) => {
      if (stopped) return undefined
      if (lock) return lead(false)
      post({ kind: 'hello' }) // someone else leads: learn whether its stream is up
      // queue for the lock: it is granted when the leader's tab closes
      return locks
        .request(LEADER_LOCK, { signal: abort.signal }, () => (stopped ? undefined : lead(true)))
        .catch((err: unknown) => {
          if (!(err instanceof DOMException && err.name === 'AbortError')) throw err
        })
    })
    .catch((err: unknown) => {
      console.error('mifal: could not elect the live stream leader', err)
    })

  return () => {
    stopped = true
    abort.abort()
    closeStream?.()
    releaseLock?.()
    channel.close()
    h.onStatus(false)
  }
}
