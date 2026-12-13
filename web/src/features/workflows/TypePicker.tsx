// Shared by the New workflow dialog ("+ New type…") and the Workflow types settings: name, icon grid, color swatches.
import { useAutoFocus } from '@/hooks/use-mobile'
import { useId, useRef, type KeyboardEvent } from 'react'
import { CheckIcon } from 'lucide-react'
import { Input } from '@/components/ui/input'
import { WORKFLOW_COLORS, WORKFLOW_ICONS, type WorkflowColor, type WorkflowIcon } from '@/lib/api/types'
import { WORKFLOW_COLOR_CLASSES, WORKFLOW_ICON_COMPONENTS, WorkflowTypeIcon } from '@/lib/workflow-style'
import { cn } from '@/lib/utils'

export interface TypeDraft {
  name: string
  icon: WorkflowIcon
  color: WorkflowColor
}

export const EMPTY_TYPE_DRAFT: TypeDraft = { name: '', icon: 'layers' as WorkflowIcon, color: 'slate' }

/** Radiogroup with roving focus: arrows move the selection (and wrap), like native radios. */
function RadioGrid<T extends string>({ label, options, value, onChange, className, children }: {
  label: string
  options: readonly T[]
  value: T
  onChange: (v: T) => void
  className?: string
  children: (opt: T, selected: boolean, props: { role: 'radio'; 'aria-checked': boolean; tabIndex: number; onClick: () => void }) => React.ReactNode
}) {
  const ref = useRef<HTMLDivElement>(null)
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const dir = e.key === 'ArrowRight' || e.key === 'ArrowDown' ? 1 : e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? -1 : 0
    if (!dir) return
    e.preventDefault()
    const at = options.indexOf(value)
    const next = options[(at + dir + options.length) % options.length]
    onChange(next)
    requestAnimationFrame(() => ref.current?.querySelector<HTMLElement>(`[data-value="${next}"]`)?.focus())
  }
  return (
    <div ref={ref} role="radiogroup" aria-label={label} onKeyDown={onKeyDown} className={className}>
      {options.map((opt) => {
        const selected = opt === value
        return children(opt, selected, { role: 'radio', 'aria-checked': selected, tabIndex: selected ? 0 : -1, onClick: () => onChange(opt) })
      })}
    </div>
  )
}

export function IconGrid({ value, color, onChange }: { value: WorkflowIcon; color: WorkflowColor; onChange: (v: WorkflowIcon) => void }) {
  return (
    <RadioGrid label="Icon" options={WORKFLOW_ICONS} value={value} onChange={onChange} className="grid grid-cols-6 gap-1.5 sm:grid-cols-8">
      {(icon, selected, props) => {
        const Icon = WORKFLOW_ICON_COMPONENTS[icon]
        return (
          <button
            key={icon}
            type="button"
            {...props}
            data-value={icon}
            data-testid={`type-icon-${icon}`}
            aria-label={icon.replace(/-/g, ' ')}
            title={icon.replace(/-/g, ' ')}
            className={cn(
              'grid aspect-square min-h-9 place-items-center rounded-lg border outline-none transition-colors focus-visible:ring-3 focus-visible:ring-ring/50 max-md:min-h-11',
              selected ? cn('border-transparent ring-2', WORKFLOW_COLOR_CLASSES[color].ring, WORKFLOW_COLOR_CLASSES[color].bg) : 'text-muted-foreground hover:bg-muted',
            )}
          >
            <Icon className={cn('size-4', selected && WORKFLOW_COLOR_CLASSES[color].fg)} aria-hidden />
          </button>
        )
      }}
    </RadioGrid>
  )
}

export function ColorSwatches({ value, onChange }: { value: WorkflowColor; onChange: (v: WorkflowColor) => void }) {
  return (
    <RadioGrid label="Color" options={WORKFLOW_COLORS} value={value} onChange={onChange} className="flex flex-wrap gap-2">
      {(color, selected, props) => (
        <button
          key={color}
          type="button"
          {...props}
          data-value={color}
          data-testid={`type-color-${color}`}
          aria-label={color}
          title={color}
          className={cn(
            'grid size-8 place-items-center rounded-full outline-none transition-shadow focus-visible:ring-3 focus-visible:ring-ring/50 max-md:size-11',
            WORKFLOW_COLOR_CLASSES[color].dot,
            selected && 'ring-2 ring-offset-2 ring-offset-background ring-foreground/70',
          )}
        >
          {selected && <CheckIcon className="size-4 text-white" aria-hidden />}
        </button>
      )}
    </RadioGrid>
  )
}

/** Name + icon + color with a live preview tile. Controlled; the owner validates and submits. */
export function TypeFields({ value, onChange, nameError, autoFocus, testIdPrefix = 'type' }: {
  value: TypeDraft
  onChange: (v: TypeDraft) => void
  nameError?: string | null
  autoFocus?: boolean
  testIdPrefix?: string
}) {
  const autoFocusOk = useAutoFocus()
  const uid = useId()
  return (
    <div className="grid gap-4">
      <div className="grid gap-1.5">
        <label htmlFor={`${uid}-name`} className="text-sm font-medium">Type name</label>
        <div className="flex items-center gap-2">
          <WorkflowTypeIcon type={value} tile className="size-10 md:size-9 [&_svg]:size-5" />
          <Input
            id={`${uid}-name`}
            data-testid={`${testIdPrefix}-name`}
            value={value.name}
            autoFocus={autoFocusOk && autoFocus}
            autoComplete="off"
            maxLength={40}
            placeholder="Bug fixing"
            aria-invalid={!!nameError || undefined}
            aria-describedby={nameError ? `${uid}-err` : undefined}
            onChange={(e) => onChange({ ...value, name: e.target.value })}
            className="h-10 md:h-9"
          />
        </div>
        {nameError && <p id={`${uid}-err`} role="alert" className="text-xs text-destructive">{nameError}</p>}
      </div>
      <div className="grid gap-1.5">
        <span className="text-sm font-medium">Icon</span>
        <IconGrid value={value.icon} color={value.color} onChange={(icon) => onChange({ ...value, icon })} />
      </div>
      <div className="grid gap-1.5">
        <span className="text-sm font-medium">Color</span>
        <ColorSwatches value={value.color} onChange={(color) => onChange({ ...value, color })} />
      </div>
    </div>
  )
}
