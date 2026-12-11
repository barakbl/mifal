import { useEffect, useReducer, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api, dailyEventsUrl, HttpError, qk } from '@/lib/api/client'
import { isDailyFinal } from '@/lib/api/types'
import type { DailyStreamFrame, DailyView } from '@/lib/api/types'
import { cursorOf, dailyReducer, EMPTY_STATE, type DailyLive } from './stream'

export type DailyConnection = 'connecting' | 'live' | 'reconnecting' | 'ended' | 'failed'

export const BACKOFF_START_MS = 1000
export const BACKOFF_MAX_MS = 10_000

type MakeSource = (url: string) => EventSource

const INITIAL: DailyLive = { entries: [], state: EMPTY_STATE }

/**
 * The live daily: loads the daily once, then follows its event stream from the last entry seen. A broken stream is
 * closed and reopened after a backoff (1 s up to 10 s) with the current cursor, so nothing is lost or shown twice.
 * Nothing is reopened once the daily is in a final state.
 */
export function useDailyStream(repo: string, id: number, userId: string, makeSource: MakeSource = (u) => new EventSource(u)) {
  const view = useQuery<DailyView>({ queryKey: qk.daily(repo, id), queryFn: () => api.getDaily(repo, id), staleTime: Infinity, refetchOnWindowFocus: false })
  const [live, dispatch] = useReducer(dailyReducer, INITIAL)
  const [connection, setConnection] = useState<DailyConnection>('connecting')
  const liveRef = useRef(live)
  liveRef.current = live
  const makeRef = useRef(makeSource)
  makeRef.current = makeSource
  const loaded = view.data

  useEffect(() => {
    if (loaded) dispatch({ type: 'load', view: loaded })
  }, [loaded])

  const ready = loaded != null
  useEffect(() => {
    if (!loaded || typeof EventSource === 'undefined') return
    let es: EventSource | null = null
    let timer: ReturnType<typeof setTimeout> | undefined
    let delay = BACKOFF_START_MS
    let stopped = false

    const open = () => {
      // the load's own dispatch may not be rendered yet on the first open, so the cursor is the higher of both
      const after = Math.max(cursorOf(liveRef.current.entries), cursorOf(loaded.entries))
      es = makeRef.current(dailyEventsUrl(repo, id, after, userId))
      es.onopen = () => {
        delay = BACKOFF_START_MS
        setConnection('live')
      }
      es.onmessage = (msg) => {
        let frame: DailyStreamFrame
        try { frame = JSON.parse(msg.data) as DailyStreamFrame } catch { return }
        dispatch({ type: 'frame', frame })
        if (frame.type === 'state' && isDailyFinal(frame.status)) {
          stopped = true
          es?.close()
          setConnection('ended')
        }
      }
      es.onerror = () => {
        es?.close()
        if (stopped) return
        setConnection('reconnecting')
        timer = setTimeout(open, delay)
        delay = Math.min(delay * 2, BACKOFF_MAX_MS)
        // a daily that is gone (404) or over cannot be reached by trying again: stop and say so
        api.getDaily(repo, id).then(
          (v) => {
            if (stopped || !isDailyFinal(v.state.status)) return
            stopped = true
            clearTimeout(timer)
            setConnection('ended')
          },
          (err) => {
            if (stopped || !(err instanceof HttpError) || err.status !== 404) return
            stopped = true
            clearTimeout(timer)
            setConnection('failed')
          },
        )
      }
    }

    if (isDailyFinal(loaded.state.status)) {
      setConnection('ended')
      return
    }
    open()
    return () => {
      stopped = true
      clearTimeout(timer)
      es?.close()
    }
  // `loaded` only matters for its first value; the stream carries on from the cursor itself
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, repo, id, userId])

  return { view: loaded, live, connection, isLoading: view.isLoading, error: view.error as Error | null, refetch: view.refetch }
}
