import type { CSSProperties, Ref } from 'react'
import { designUrl } from '@/lib/api/client'
import { useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'

/** The only sandbox tokens a demo gets: it may run scripts and submit its own forms (the `submit` handler runs; the CSP's `form-action 'none'` blocks a real submission), and nothing else. */
export const DEMO_SANDBOX = 'allow-scripts allow-forms'

/**
 * One version of a demo, in a sandboxed frame. Demos are written by agents, so they are untrusted:
 * the sandbox has NO origin token, which makes the demo an opaque origin that cannot read mifal's cookies, storage or
 * API, or reach into this page (`parent.document` throws). Never add one. The server adds a CSP that also blocks
 * the network (docs/design-studio.md); a test pins both.
 */
export function DemoFrame({
  number, option, version, hash = '', className, style, frameRef, onLoad,
}: {
  number: number; option: string; version: string; className?: string; style?: CSSProperties
  /** `#screen=…&state=…`: the screen and state to show (the demo listens to its hash) */
  hash?: string
  /** the studio page talks to the demo with postMessage through this frame (pins.ts) */
  frameRef?: Ref<HTMLIFrameElement>; onLoad?: () => void
}) {
  const repo = useRepoId()
  return (
    <iframe
      ref={frameRef}
      onLoad={onLoad}
      data-testid="demo-frame"
      title={`Demo ${option} ${version}`}
      src={designUrl(repo, number, option, version) + hash}
      sandbox={DEMO_SANDBOX}
      referrerPolicy="no-referrer"
      loading="lazy"
      style={style}
      className={cn('block h-full min-h-[24rem] w-full border-0 bg-white', className)}
    />
  )
}
