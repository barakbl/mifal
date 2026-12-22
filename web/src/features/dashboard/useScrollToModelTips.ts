import { useEffect } from 'react'
import { useLocation } from 'react-router'

/** The Inbox reminder links to `/dashboard?repo=…#model-tips`: scroll there once the section is on the page. */
export function useScrollToModelTips(ready: boolean) {
  const { hash } = useLocation()
  useEffect(() => {
    if (ready && hash === '#model-tips') document.getElementById('model-tips')?.scrollIntoView({ block: 'start' })
  }, [ready, hash])
}
