// The studio page's side of the pin script's message channel (server seeds/design-kit/pin.js): it tells the demo frame the
// mode, the markers to draw, the focused one and the theme, and hands back what the demo reports (a click, "ready").
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { Pin } from '@/lib/api/types'
import { framePins, isFromFrame, parsePinMessage, type PinClick } from './pins'

export interface BridgeOptions {
  /** the demo reports clicks (a pin spot or, with `inspect`, an element) */
  mode: boolean
  inspect?: boolean
  pins: Pin[]
  focused: string | null
  /** the theme to show the demo in; null leaves the demo as it is */
  theme?: 'light' | 'dark' | null
  onClick?: (click: PinClick) => void
}

export function useDemoBridge({ mode, inspect = false, pins, focused, theme = null, onClick }: BridgeOptions) {
  const frameRef = useRef<HTMLIFrameElement>(null)
  // counts the times the demo (re)loaded: everything is sent again then
  const [loaded, setLoaded] = useState(0)
  const post = useCallback((msg: Record<string, unknown>) => {
    frameRef.current?.contentWindow?.postMessage({ source: 'mifal-studio', ...msg }, '*')
  }, [])
  const markers = useMemo(() => framePins(pins), [pins])
  const onClickRef = useRef(onClick)
  useEffect(() => { onClickRef.current = onClick })
  useEffect(() => { post({ type: 'mode', on: mode, inspect: mode && inspect }) }, [post, mode, inspect, loaded])
  useEffect(() => { post({ type: 'pins', pins: markers }) }, [post, markers, loaded])
  useEffect(() => { post({ type: 'focus', id: focused }) }, [post, focused])
  useEffect(() => { post({ type: 'theme', theme }) }, [post, theme, loaded])
  useEffect(() => {
    const onMessage = (e: MessageEvent) => {
      if (!isFromFrame(e.source, frameRef.current)) return
      const d = e.data as { source?: unknown; type?: unknown } | null
      if (d && d.source === 'mifal-pin' && d.type === 'ready') { setLoaded((n) => n + 1); return }
      const click = parsePinMessage(e.data)
      if (click && mode) onClickRef.current?.(click)
    }
    window.addEventListener('message', onMessage)
    return () => window.removeEventListener('message', onMessage)
  }, [mode])
  const onLoad = useCallback(() => setLoaded((n) => n + 1), [])
  return { frameRef, onLoad }
}
