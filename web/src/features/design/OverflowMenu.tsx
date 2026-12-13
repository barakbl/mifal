// The "more actions" menu of the design studio on a phone: secondary actions live here so the primary one stays visible.
// It renders on small screens only (`md:hidden`); on desktop the same actions are plain buttons.
import type { ReactNode } from 'react'
import { EllipsisIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'

export type OverflowItem = {
  id: string; label: string; icon?: ReactNode; onSelect: () => void; disabled?: boolean; destructive?: boolean
  /** why the item is disabled: printed under the label, since a menu item has no tap-to-explain */
  reason?: string
}

export function OverflowMenu({ items, testId = 'more-actions', className, label = 'More actions' }: {
  items: OverflowItem[]; testId?: string; className?: string
  /** the accessible name: distinct per menu so a screen-reader user can tell them apart */
  label?: string
}) {
  if (items.length === 0) return null
  return (
    <div className={`md:hidden ${className ?? ''}`}>
      <DropdownMenu>
        <DropdownMenuTrigger
          render={<Button variant="outline" size="icon" aria-label={label} data-testid={testId} className="size-11" />}
        >
          <EllipsisIcon />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-auto min-w-56">
          {items.map((it) => (
            <DropdownMenuItem
              key={it.id} data-testid={`${it.id}-menu`} disabled={it.disabled} variant={it.destructive ? 'destructive' : 'default'}
              className="min-h-11 px-3 text-base" onClick={it.onSelect}
            >
              {it.icon}
              <span className="flex flex-col">
                {it.label}
                {it.disabled && it.reason && <span className="text-xs font-normal text-muted-foreground" data-testid={`${it.id}-reason`}>{it.reason}</span>}
              </span>
            </DropdownMenuItem>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  )
}
