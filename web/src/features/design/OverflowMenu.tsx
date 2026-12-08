// The "more actions" menu of the design studio on a phone: secondary actions live here so the primary one stays visible.
// It renders on small screens only (`md:hidden`); on desktop the same actions are plain buttons.
import type { ReactNode } from 'react'
import { EllipsisIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'

export type OverflowItem = {
  id: string; label: string; icon?: ReactNode; onSelect: () => void; disabled?: boolean; destructive?: boolean
}

export function OverflowMenu({ items, testId = 'more-actions', className }: { items: OverflowItem[]; testId?: string; className?: string }) {
  if (items.length === 0) return null
  return (
    <div className={`md:hidden ${className ?? ''}`}>
      <DropdownMenu>
        <DropdownMenuTrigger
          render={<Button variant="outline" size="icon" aria-label="More actions" data-testid={testId} className="size-11" />}
        >
          <EllipsisIcon />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-auto min-w-56">
          {items.map((it) => (
            <DropdownMenuItem
              key={it.id} data-testid={`${it.id}-menu`} disabled={it.disabled} variant={it.destructive ? 'destructive' : 'default'}
              className="min-h-11 px-3 text-base" onClick={it.onSelect}
            >
              {it.icon} {it.label}
            </DropdownMenuItem>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  )
}
