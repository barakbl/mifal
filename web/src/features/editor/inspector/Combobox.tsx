import { Fragment, useState } from 'react'
import { Check, ChevronsUpDown } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from '@/components/ui/command'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { cn } from '@/lib/utils'

export interface ComboOption {
  value: string
  label: string
  description?: string
  warn?: boolean
  mono?: boolean
  /** subtle chip after the label, e.g. an agent role */
  chip?: string
  /** options with the same group are listed together under a heading (first-seen order) */
  group?: string
}

interface Props {
  value: string | null
  options: ComboOption[]
  onChange: (value: string) => void
  placeholder: string
  searchPlaceholder?: string
  emptyText?: string
  testId: string
  invalid?: boolean
  loading?: boolean
  /** shown when the current value is not among the options */
  fallbackLabel?: string
  id?: string
}

/** Searchable single-select (Popover + cmdk). */
export function Combobox({
  value, options, onChange, placeholder, searchPlaceholder = 'Search…', emptyText = 'No matches.',
  testId, invalid, loading, fallbackLabel, id,
}: Props) {
  const [open, setOpen] = useState(false)
  const current = options.find((o) => o.value === value)
  const groups = groupOptions(options)
  const label = current?.label ?? (value ? (fallbackLabel ?? value) : null)
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger
        render={
          <Button
            id={id}
            type="button"
            variant="outline"
            role="combobox"
            aria-expanded={open}
            aria-invalid={invalid || undefined}
            data-testid={testId}
            className="h-10 w-full justify-between px-2.5 font-normal md:h-8"
          />
        }
      >
        <span className={cn('truncate', !label && 'text-muted-foreground', current?.mono && 'font-mono text-[13px]')}>
          {loading && !label ? 'Loading…' : (label ?? placeholder)}
        </span>
        <ChevronsUpDown className="size-3.5 opacity-60" aria-hidden />
      </PopoverTrigger>
      <PopoverContent align="start" className="w-(--anchor-width) min-w-64 gap-0 p-0">
        <Command>
          <CommandInput placeholder={searchPlaceholder} data-testid={`${testId}-search`} />
          <CommandList>
            <CommandEmpty>{emptyText}</CommandEmpty>
            {groups.map(([heading, items]) => {
              const rows = items.map((o) => (
                  <CommandItem
                    key={o.value}
                    value={`${o.label} ${o.description ?? ''} ${o.value}`}
                    data-testid={`${testId}-option-${o.value}`}
                    data-checked={o.value === value}
                    onSelect={() => {
                      onChange(o.value)
                      setOpen(false)
                    }}
                    className="min-h-11 items-start py-2 md:min-h-0"
                  >
                    <span className="min-w-0 flex-1">
                      <span className="flex items-center gap-1.5">
                        <span className={cn('truncate', o.mono && 'font-mono text-[13px]', o.warn && 'text-node-check')}>{o.label}</span>
                        {o.chip && <span className="shrink-0 rounded-md bg-muted px-1.5 py-px text-[10.5px] font-medium text-muted-foreground">{o.chip}</span>}
                      </span>
                      {o.description && <span className="block truncate text-xs text-muted-foreground">{o.description}</span>}
                    </span>
                    {o.value === value && <Check className="mt-0.5 size-4" aria-hidden />}
                  </CommandItem>
              ))
              return heading ? <CommandGroup key={heading} heading={heading}>{rows}</CommandGroup> : <Fragment key="__ungrouped">{rows}</Fragment>
            })}
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  )
}

/** Splits options into [heading, options] runs, keeping the order in which each group first appears. */
export function groupOptions(options: ComboOption[]): [string | null, ComboOption[]][] {
  const out: [string | null, ComboOption[]][] = []
  for (const o of options) {
    const g = o.group ?? null
    const hit = out.find(([h]) => h === g)
    if (hit) hit[1].push(o)
    else out.push([g, [o]])
  }
  return out
}
