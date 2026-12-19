import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { QueryClient } from '@tanstack/react-query'
import { startSharedStream, type StreamHandlers } from './sharedStream'
import type { ServerEvent } from './types'

class FakeEventSource {
  static all: FakeEventSource[] = []
  onopen: (() => void) | null = null
  onmessage: ((m: { data: string }) => void) | null = null
  onerror: (() => void) | null = null
  closed = false
  url: string
  constructor(url: string) {
    this.url = url
    FakeEventSource.all.push(this)
  }
  close() {
    this.closed = true
  }
  open() {
    this.onopen?.()
  }
  emit(e: ServerEvent) {
    this.onmessage?.({ data: JSON.stringify(e) })
  }
}

class FakeChannel {
  static byName = new Map<string, Set<FakeChannel>>()
  onmessage: ((ev: MessageEvent) => void) | null = null
  name: string
  constructor(name: string) {
    this.name = name
    if (!FakeChannel.byName.has(name)) FakeChannel.byName.set(name, new Set())
    FakeChannel.byName.get(name)!.add(this)
  }
  postMessage(data: unknown) {
    for (const c of FakeChannel.byName.get(this.name) ?? []) if (c !== this) c.onmessage?.({ data } as MessageEvent)
  }
  close() {
    FakeChannel.byName.get(this.name)?.delete(this)
  }
}

type LockCb = (lock: { name: string } | null) => unknown
class FakeLocks {
  held = false
  queue: Array<() => void> = []
  request(name: string, a: object | LockCb, b?: LockCb): Promise<unknown> {
    const opts = (typeof a === 'function' ? {} : a) as { ifAvailable?: boolean; signal?: AbortSignal }
    const cb = (typeof a === 'function' ? a : b) as LockCb
    return new Promise((resolve, reject) => {
      const run = async () => {
        this.held = true
        try {
          resolve(await cb({ name }))
        } catch (err) {
          reject(err)
        } finally {
          this.held = false
          this.queue.shift()?.()
        }
      }
      if (!this.held) void run()
      else if (opts.ifAvailable) Promise.resolve(cb(null)).then(resolve, reject)
      else {
        this.queue.push(run)
        opts.signal?.addEventListener('abort', () => {
          this.queue = this.queue.filter((q) => q !== run)
          reject(new DOMException('aborted', 'AbortError'))
        })
      }
    })
  }
}

const flush = async () => {
  for (let i = 0; i < 10; i++) await Promise.resolve()
}

function tab() {
  const qc = new QueryClient()
  const invalidate = vi.spyOn(qc, 'invalidateQueries').mockResolvedValue()
  const status: boolean[] = []
  // `applyServerEvent` keeps one flush timer for the module, so two tabs in one test would share it: the events each
  // tab receives are recorded here, and events.test.ts covers how they are applied to a query client.
  const events: ServerEvent[] = []
  const handlers: StreamHandlers = {
    onEvent: (e) => events.push(e),
    onStatus: (c) => status.push(c),
    onResync: () => void qc.invalidateQueries(),
  }
  return { qc, invalidate, status, events, handlers }
}

describe('startSharedStream', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    FakeEventSource.all = []
    FakeChannel.byName.clear()
    vi.stubGlobal('EventSource', FakeEventSource)
    vi.stubGlobal('BroadcastChannel', FakeChannel)
    vi.stubGlobal('navigator', { locks: new FakeLocks() })
  })
  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('two tabs open one EventSource, and the leader relays each event to the other tab', async () => {
    const a = tab()
    const b = tab()
    const stopA = startSharedStream(a.handlers)
    await flush()
    const stopB = startSharedStream(b.handlers)
    await flush()
    expect(FakeEventSource.all).toHaveLength(1)
    FakeEventSource.all[0].open()
    FakeEventSource.all[0].emit({ type: 'repos' })
    expect(a.events).toEqual([{ type: 'repos' }])
    expect(b.events).toEqual([{ type: 'repos' }])
    expect(b.status.at(-1)).toBe(true)
    stopA()
    stopB()
  })

  it('when the leader releases its lock, the other tab opens the stream and invalidates its queries', async () => {
    const a = tab()
    const b = tab()
    const stopA = startSharedStream(a.handlers)
    await flush()
    const stopB = startSharedStream(b.handlers)
    await flush()
    FakeEventSource.all[0].open()
    stopA() // the leader's tab closes
    await flush()
    expect(FakeEventSource.all[0].closed).toBe(true)
    expect(FakeEventSource.all).toHaveLength(2)
    expect(b.invalidate).not.toHaveBeenCalled()
    FakeEventSource.all[1].open()
    expect(b.invalidate).toHaveBeenCalledWith()
    FakeEventSource.all[1].emit({ type: 'repos' })
    expect(b.events).toEqual([{ type: 'repos' }])
    stopB()
    expect(FakeEventSource.all[1].closed).toBe(true)
  })

  it('a tab that stops while waiting for the lock never opens a stream', async () => {
    const a = tab()
    const b = tab()
    const stopA = startSharedStream(a.handlers)
    await flush()
    const stopB = startSharedStream(b.handlers)
    await flush()
    stopB()
    stopA()
    await flush()
    expect(FakeEventSource.all).toHaveLength(1)
  })

  it('a stop before the first lock callback runs opens no stream and holds no lock', async () => {
    const held: string[] = []
    vi.stubGlobal('navigator', {
      locks: {
        // the browser grants the lock later than the call, as it does
        request: (name: string, _o: object, cb: LockCb) =>
          Promise.resolve().then(async () => {
            held.push(name)
            try {
              return await cb({ name })
            } finally {
              held.pop()
            }
          }),
      },
    })
    const stop = startSharedStream(tab().handlers)
    stop()
    await flush()
    expect(FakeEventSource.all).toHaveLength(0)
    expect(held).toHaveLength(0)
  })

  it('without navigator.locks each tab opens its own stream', async () => {
    vi.stubGlobal('navigator', {})
    const a = tab()
    const b = tab()
    const stops = [startSharedStream(a.handlers), startSharedStream(b.handlers)]
    await flush()
    expect(FakeEventSource.all).toHaveLength(2)
    FakeEventSource.all[0].emit({ type: 'repos' })
    expect(a.events).toHaveLength(1)
    expect(b.events).toHaveLength(0)
    stops.forEach((s) => s())
  })

  it('without BroadcastChannel each tab opens its own stream', async () => {
    vi.stubGlobal('BroadcastChannel', undefined)
    const stops = [startSharedStream(tab().handlers), startSharedStream(tab().handlers)]
    await flush()
    expect(FakeEventSource.all).toHaveLength(2)
    stops.forEach((s) => s())
  })

  it('the leader reconnects after a drop and invalidates', async () => {
    const a = tab()
    const stop = startSharedStream(a.handlers)
    await flush()
    FakeEventSource.all[0].open()
    FakeEventSource.all[0].onerror?.()
    await vi.advanceTimersByTimeAsync(2000)
    expect(FakeEventSource.all).toHaveLength(2)
    FakeEventSource.all[1].open()
    expect(a.invalidate).toHaveBeenCalledWith()
    stop()
  })
})
