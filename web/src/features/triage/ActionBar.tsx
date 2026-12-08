import { Loader2Icon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { ABOVE_TAB_BAR } from '@/components/mobile-tab-bar'
import { cn } from '@/lib/utils'
import type { ActionLabels } from './lib'

function Tip({ tip, children }: { tip: string; children: React.ReactElement }) {
  return (
    <Tooltip>
      <TooltipTrigger render={children} />
      <TooltipContent>{tip}</TooltipContent>
    </Tooltip>
  )
}

/**
 * The last element of the page, `sticky` (not `fixed`): at the end of the scroll nothing sits under it, and the "Will save"
 * line is part of it, so it is never hidden. On a phone it stays above the tab bar.
 */
export function ActionBar(p: {
  labels: ActionLabels
  summary: string
  saving: boolean
  canPrimary: boolean
  canBack: boolean
  onPrimary: () => void
  onSkip: () => void
  onCustomise: () => void
  onBack: () => void
}) {
  const { labels } = p
  return (
    <div
      data-testid="triage-actions" aria-busy={p.saving}
      className={cn('sticky bottom-0 z-20 -mx-4 border-t bg-background/95 px-4 py-3 backdrop-blur sm:-mx-6 sm:px-6 md:bottom-0', ABOVE_TAB_BAR)}
    >
      <div className="mx-auto flex max-w-3xl flex-col gap-2">
        <p data-testid="triage-summary" className="text-sm text-muted-foreground break-words">{p.summary}</p>
        <div className="flex flex-wrap items-center gap-2">
          {p.canBack ? (
            <Button type="button" variant="ghost" disabled={p.saving} onClick={p.onBack} className="max-md:h-11">Back</Button>
          ) : (
            <Button type="button" variant="ghost" disabled={p.saving} onClick={p.onSkip} className="max-md:h-11">Skip</Button>
          )}
          <div className="flex-1" />
          {labels.customise && (
            <Tip tip={labels.customise.tip}>
              <Button type="button" variant="outline" disabled={p.saving || !p.canPrimary} onClick={p.onCustomise} className="max-md:h-11">{labels.customise.label}</Button>
            </Tip>
          )}
          <Tip tip={labels.primaryTip}>
            <Button type="button" data-testid="triage-primary" disabled={p.saving || !p.canPrimary} onClick={p.onPrimary} className="max-md:h-11">
              {p.saving ? <><Loader2Icon className="animate-spin" aria-hidden />Saving…</> : labels.primary}
            </Button>
          </Tip>
        </div>
      </div>
    </div>
  )
}
