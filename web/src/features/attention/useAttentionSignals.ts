import { useEffect, useRef } from 'react'
import { useLocation, useNavigate } from 'react-router'
import faviconSvg from '../../../public/favicon.svg?raw'
import { useAttention } from '@/features/inbox/useAttention'
import {
  claimIds, isNotifyKind, markNotified, notificationTitle, readPermission, setFocusRecord, shouldSuppress, useNotifyPref,
} from './notifications'

const ICON = '/favicon.svg'
const COUNT_PREFIX = /^\(\d+\)\s/

/** The tab title is "(N) <page title>" while N > 0. Watches the head, so every page's own title keeps working. */
export function useAttentionTitle(count: number) {
  useEffect(() => {
    const apply = () => {
      const base = document.title.replace(COUNT_PREFIX, '')
      const want = count > 0 ? `(${count}) ${base}` : base
      if (document.title !== want) document.title = want
    }
    apply()
    const obs = new MutationObserver(apply)
    obs.observe(document.head, { childList: true, characterData: true, subtree: true })
    return () => { obs.disconnect() }
  }, [count])
}

/** The logo with a red dot in the corner, as a data URL (a favicon cannot load other files). */
export function favicon(withDot: boolean): string {
  if (!withDot) return ICON
  const dot = '<circle cx="39" cy="9" r="9" fill="#ef4444" stroke="#fff" stroke-width="2"/>'
  return `data:image/svg+xml,${encodeURIComponent(faviconSvg.replace('</svg>', `${dot}</svg>`))}`
}

/** A dot on the favicon while N > 0. */
export function useAttentionFavicon(count: number) {
  useEffect(() => {
    let link = document.querySelector<HTMLLinkElement>('link[rel~="icon"]')
    if (!link) {
      link = document.createElement('link')
      link.rel = 'icon'
      link.type = 'image/svg+xml'
      document.head.appendChild(link)
    }
    link.href = favicon(count > 0)
  }, [count])
}

/** One browser notification per new item, once across tabs and reloads, never for the page the owner is looking at. */
export function useAttentionNotifications() {
  const items = useAttention().data?.items
  const on = useNotifyPref()
  const active = on && readPermission() === 'granted'
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const navRef = useRef(navigate)
  navRef.current = navigate

  // tell the other tabs which page this one shows while the owner looks at it
  useEffect(() => {
    const mark = () => setFocusRecord(document.visibilityState === 'visible' && document.hasFocus() ? pathname : null)
    mark()
    const timer = window.setInterval(mark, 10_000)
    window.addEventListener('focus', mark)
    window.addEventListener('blur', mark)
    document.addEventListener('visibilitychange', mark)
    return () => {
      window.clearInterval(timer)
      window.removeEventListener('focus', mark)
      window.removeEventListener('blur', mark)
      document.removeEventListener('visibilitychange', mark)
      setFocusRecord(null)
    }
  }, [pathname])

  // turning the switch on does not announce what was already waiting
  const wasActive = useRef(active)
  useEffect(() => {
    if (active && !wasActive.current && items) markNotified(items.map((i) => i.id))
    wasActive.current = active
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only the switch turning on matters
  }, [active])

  useEffect(() => {
    if (!active || !items) return
    const fresh = items.filter(isNotifyKind)
    void claimIds(fresh.map((i) => i.id)).then((won) => {
      for (const item of fresh.filter((i) => won.includes(i.id))) {
        if (shouldSuppress(item)) continue
        const n = new Notification(notificationTitle(item), { body: item.summary, tag: item.id })
        n.onclick = () => {
          window.focus()
          n.close()
          void navRef.current(item.link)
        }
      }
    })
  }, [active, items])
}
