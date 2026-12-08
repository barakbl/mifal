import { useEffect } from 'react'
import { toast } from 'sonner'
import { useNavigate } from 'react-router'
import { onTriageNew } from '@/lib/api/events'

/** Events arriving within this window make one toast ("3 new tickets"), not three. */
export const BATCH_MS = 1000
const TOAST_ID = 'triage-new'

/** The in-app notification when new tickets arrive to triage: a toast with a way in. Mounted once (RootLayout). */
export function TriageSignals() {
  const navigate = useNavigate()
  useEffect(() => {
    let titles: string[] = []
    let timer: number | undefined
    const flush = () => {
      timer = undefined
      const n = titles.length
      const first = titles[0]
      titles = []
      if (n === 0) return
      toast(n === 1 ? `New ticket: ${first}` : `${n} new tickets to triage`, {
        id: TOAST_ID,
        action: { label: 'View', onClick: () => void navigate('/triage') },
      })
    }
    const off = onTriageNew((e) => {
      titles.push(e.title)
      if (timer === undefined) timer = window.setTimeout(flush, BATCH_MS)
    })
    return () => {
      off()
      window.clearTimeout(timer)
    }
  }, [navigate])
  return null
}
