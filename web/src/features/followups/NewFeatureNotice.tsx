import { useState } from 'react'
import { SparklesIcon, XIcon } from 'lucide-react'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import { useFeatures } from '@/features/toggles/useFeature'

/** A one-line, dismissible notice while a feature that replaces this page is off: it links to the toggle on the
 *  Toggles page. Dismissal is remembered per toggle in localStorage. */
export function NewFeatureNotice({ toggle, children }: { toggle: string; children: string }) {
  const key = `mifal:notice-dismissed:${toggle}`
  const [gone, setGone] = useState(() => {
    try {
      return window.localStorage.getItem(key) === '1'
    } catch {
      return false
    }
  })
  const q = useFeatures()
  // only when the toggles loaded and this one is declared and off: not while loading or when /api/features failed
  const known = q.isSuccess && q.data.toggles.some((t) => t.name === toggle && t.state === 'off')
  if (gone || !known) return null
  const dismiss = () => {
    try {
      window.localStorage.setItem(key, '1')
    } catch { /* private mode: dismissed for this visit only */ }
    setGone(true)
  }
  return (
    <div data-testid="feature-notice" role="status" className="mb-4 flex items-center gap-2 rounded-lg border border-brand/30 bg-brand/5 px-3 py-2 text-sm">
      <SparklesIcon className="size-4 shrink-0 text-brand" aria-hidden />
      <p className="min-w-0 flex-1">
        {children}.{' '}
        <Link to={`/toggles#${toggle}`} data-testid="feature-notice-link" className="font-medium underline underline-offset-4 hover:text-brand max-md:inline-block max-md:py-2">
          Turn it on
        </Link>
      </p>
      <Button type="button" variant="ghost" size="icon-sm" aria-label="Dismiss" data-testid="feature-notice-dismiss" className="max-md:size-11" onClick={dismiss}>
        <XIcon />
      </Button>
    </div>
  )
}
