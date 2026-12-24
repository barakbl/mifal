import { CheckCheckIcon, LayersIcon, XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'

interface Props {
  count: number
  checking: boolean
  onClose: () => void
  onMerge: () => void
  onFixed: () => void
  onClear: () => void
}

/** Sticky bar with the selected count and the bulk actions; sits above the mobile tab bar. */
export function BulkBar({ count, checking, onClose, onMerge, onFixed, onClear }: Props) {
  return (
    <div
      role="region"
      aria-label="Bulk actions"
      data-testid="bulk-bar"
      className="fixed inset-x-0 bottom-0 z-30 border-t bg-background/95 px-3 py-2 shadow-lg backdrop-blur md:pb-[calc(0.5rem+var(--safe-bottom))] max-md:bottom-[calc(3.5rem+var(--safe-bottom))]"
    >
      <div className="mx-auto flex max-w-4xl flex-wrap items-center gap-2">
        <span className="mr-auto text-sm font-medium" data-testid="bulk-count" aria-live="polite">{count} selected</span>
        <Button type="button" size="sm" className="max-md:h-11" onClick={onMerge}><LayersIcon /> One ticket</Button>
        <Button type="button" size="sm" variant="outline" className="max-md:h-11" onClick={onClose}><XIcon /> Close selected</Button>
        <Button type="button" size="sm" variant="outline" className="max-md:h-11" disabled={checking} onClick={onFixed}><CheckCheckIcon /> {checking ? 'Checking…' : 'Find already-fixed'}</Button>
        <Button type="button" size="sm" variant="ghost" className="max-md:h-11" onClick={onClear}>Clear</Button>
      </div>
    </div>
  )
}
