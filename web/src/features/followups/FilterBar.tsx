import { useState } from 'react'
import { SlidersHorizontalIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { useIsMobile } from '@/hooks/use-mobile'
import { cn } from '@/lib/utils'
import type { FollowUp } from '@/lib/api/types'
import { activeFilterCount, optionsFor, type Filters } from './grouping'

const LABEL: Record<string, string> = { high: 'High', medium: 'Medium', low: 'Low', unranked: 'Unranked' }

interface PanelProps { items: FollowUp[]; filters: Filters; onChange: (f: Filters) => void }

function Chips({ title, field, items, filters, onChange }: PanelProps & { title: string; field: keyof Filters }) {
  const options = optionsFor(items, filters, field)
  if (options.length === 0) return null
  const toggle = (v: string) => {
    const cur = filters[field]
    onChange({ ...filters, [field]: cur.includes(v) ? cur.filter((x) => x !== v) : [...cur, v] })
  }
  return (
    <div role="group" aria-label={title} data-testid={`filter-${field}`} className="flex flex-wrap items-center gap-1.5">
      <span className="mr-1 text-xs font-medium text-muted-foreground">{title}</span>
      {options.map((o) => {
        const on = filters[field].includes(o.value)
        return (
          <button
            key={o.value}
            type="button"
            aria-pressed={on}
            data-testid={`filter-${field}-${o.value}`}
            onClick={() => toggle(o.value)}
            className={cn(
              'inline-flex h-7 items-center gap-1.5 rounded-full border px-2.5 text-xs transition-colors focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ring max-md:h-10 max-md:px-3.5 max-md:text-sm',
              on ? 'border-primary bg-primary text-primary-foreground' : 'bg-background hover:bg-muted',
            )}
          >
            {field === 'impact' ? (LABEL[o.value] ?? o.value) : o.value}
            <span className={cn('tabular-nums', on ? 'opacity-80' : 'text-muted-foreground')}>{o.count}</span>
          </button>
        )
      })}
    </div>
  )
}

function Panel(props: PanelProps) {
  return (
    <div className="flex flex-col gap-3">
      <Chips {...props} title="Impact" field="impact" />
      <Chips {...props} title="Reviewer" field="reviewer" />
      <Chips {...props} title="Category" field="category" />
    </div>
  )
}

/** The filters above the list; on mobile a button opens them in a sheet. */
export function FilterBar({ items, filters, onChange }: PanelProps) {
  const mobile = useIsMobile()
  const [open, setOpen] = useState(false)
  const n = activeFilterCount(filters)
  if (!mobile) {
    return (
      <div data-testid="filter-bar" className="rounded-xl border bg-card p-3">
        <Panel items={items} filters={filters} onChange={onChange} />
      </div>
    )
  }
  return (
    <>
      <Button type="button" variant="outline" className="h-11" data-testid="filters-open" onClick={() => setOpen(true)}>
        <SlidersHorizontalIcon /> Filters{n > 0 ? ` (${n})` : ''}
      </Button>
      <Sheet open={open} onOpenChange={setOpen}>
        <SheetContent side="bottom" className="max-h-[85dvh] overflow-y-auto" data-testid="filter-sheet">
          <SheetHeader>
            <SheetTitle>Filters</SheetTitle>
            <SheetDescription>Pick any number of options in each group.</SheetDescription>
          </SheetHeader>
          <div className="px-4"><Panel items={items} filters={filters} onChange={onChange} /></div>
          <div className="flex gap-2 p-4">
            {n > 0 && <Button type="button" variant="outline" className="h-11 flex-1" onClick={() => onChange({ impact: [], reviewer: [], category: [] })}>Clear</Button>}
            <Button type="button" className="h-11 flex-1" onClick={() => setOpen(false)}>Done</Button>
          </div>
        </SheetContent>
      </Sheet>
    </>
  )
}
