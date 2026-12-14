import { useEffect, useMemo, useRef, useState } from 'react'
import { Hint } from '@/components/hint'
import { EllipsisIcon, SearchIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Textarea } from '@/components/ui/textarea'
import { useIsMobile } from '@/hooks/use-mobile'
import type { ActiveSkill, Skill } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { SkillIcon } from './SkillIcon'

/** How many skills get their own button on desktop; the rest go in the "Skills ⋯" menu. */
export const MAX_INLINE_SKILLS = 3
export const MAX_SKILL_NOTES = 2000

export interface SkillBarProps {
  skills: ActiveSkill[]
  /** press a skill (with the notes box's text when it was opened) */
  onStart: (skill: Skill, args: string) => void
  disabled?: boolean
  className?: string
  /** the active-skills query failed: say so instead of showing nothing (which reads as "no skills") */
  error?: boolean
  onRetry?: () => void
}

/**
 * The active skills of a chat as buttons: up to three inline in priority order, the rest in a searchable menu. On
 * mobile everything is in the menu. Every skill has a "with notes" way in that opens a box for its arguments.
 * Renders nothing without skills (a short note when `error` says they could not be loaded).
 */
export function SkillBar({ skills, onStart, disabled, className, error, onRetry }: SkillBarProps) {
  const mobile = useIsMobile()
  const [notesFor, setNotesFor] = useState<Skill | null>(null)
  const notesRef = useRef<HTMLTextAreaElement>(null)
  // the form opens after a tap on "with notes": the person asked to type, so focus moves in (not on page load)
  useEffect(() => { if (notesFor) notesRef.current?.focus() }, [notesFor])
  const [notes, setNotes] = useState('')
  const [menuOpen, setMenuOpen] = useState(false)
  if (skills.length === 0) {
    if (!error) return null
    return (
      <p role="status" data-testid="skill-bar-error" className={cn('flex flex-wrap items-center gap-2 text-xs text-muted-foreground', className)}>
        Skills unavailable
        {onRetry && <Button type="button" variant="ghost" size="sm" className="max-md:h-11" onClick={onRetry}>Retry</Button>}
      </p>
    )
  }
  const list = skills.map((a) => a.skill)
  const inline = mobile ? [] : list.slice(0, MAX_INLINE_SKILLS)
  const overflow = mobile ? list : list.slice(MAX_INLINE_SKILLS)

  const start = (skill: Skill, args = '') => {
    setNotesFor(null)
    setNotes('')
    setMenuOpen(false)
    onStart(skill, args.trim())
  }
  const openNotes = (skill: Skill) => {
    setMenuOpen(false)
    setNotes('')
    setNotesFor(skill)
  }

  return (
    <div className={cn('flex flex-col gap-2', className)} data-testid="skill-bar">
      <div className="flex flex-wrap items-center gap-1.5">
        {inline.map((s) => (
          <span key={s.id} className="inline-flex items-center" data-testid={`skill-${s.id}`}>
            <Hint text={s.purpose || undefined} focusable={false}><Button
              type="button" variant="outline" size="sm" disabled={disabled} onClick={() => start(s)}
              className="rounded-r-none"
            >
              <SkillIcon name={s.icon} /> <span className="max-w-[12rem] truncate">{s.label}</span>
            </Button></Hint>
            <Button
              type="button" variant="outline" size="sm" disabled={disabled} onClick={() => openNotes(s)}
              aria-label={`${s.label} with notes`} className="-ml-px rounded-l-none px-1.5"
            >
              <EllipsisIcon />
            </Button>
          </span>
        ))}
        {overflow.length > 0 && (
          <SkillMenu
            skills={overflow} open={menuOpen} onOpenChange={setMenuOpen} disabled={disabled} onStart={start} onNotes={openNotes}
          />
        )}
      </div>
      {notesFor && (
        <form
          className="space-y-2 rounded-lg border bg-card p-2" data-testid="skill-notes"
          onSubmit={(e) => { e.preventDefault(); start(notesFor, notes) }}
        >
          <label className="text-xs font-medium text-muted-foreground" htmlFor="skill-notes-input">Notes for {notesFor.label}</label>
          <Textarea
            id="skill-notes-input" ref={notesRef} rows={2} maxLength={MAX_SKILL_NOTES} value={notes}
            onChange={(e) => setNotes(e.target.value)} placeholder="Anything the skill should know (optional)"
            className="max-h-32 min-h-14 resize-none"
          />
          <div className="flex gap-2">
            <Button type="submit" size="sm" disabled={disabled}>Run {notesFor.label}</Button>
            <Button type="button" size="sm" variant="ghost" onClick={() => setNotesFor(null)}>Cancel</Button>
          </div>
        </form>
      )}
    </div>
  )
}

function SkillMenu({ skills, open, onOpenChange, disabled, onStart, onNotes }: {
  skills: Skill[]
  open: boolean
  onOpenChange: (open: boolean) => void
  disabled?: boolean
  onStart: (skill: Skill) => void
  onNotes: (skill: Skill) => void
}) {
  const [q, setQ] = useState('')
  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase()
    return needle ? skills.filter((s) => `${s.label} ${s.purpose} ${s.name}`.toLowerCase().includes(needle)) : skills
  }, [skills, q])
  return (
    <Popover open={open} onOpenChange={(o) => { onOpenChange(o); if (!o) setQ('') }}>
      <PopoverTrigger render={<Button type="button" variant="outline" size="sm" disabled={disabled} data-testid="skill-menu" />}>
        Skills <EllipsisIcon />
      </PopoverTrigger>
      <PopoverContent align="start" className="w-72 gap-2 p-2" data-testid="skill-menu-list">
        <div className="relative">
          <SearchIcon className="pointer-events-none absolute top-1/2 left-2 size-3.5 -translate-y-1/2 text-muted-foreground" aria-hidden />
          <Input aria-label="Search skills" placeholder="Search skills" value={q} onChange={(e) => setQ(e.target.value)} className="pl-7" />
        </div>
        <ul className="max-h-60 overflow-y-auto">
          {shown.map((s) => (
            <li key={s.id} className="flex items-center gap-1" data-testid={`skill-item-${s.id}`}>
              <button
                type="button" onClick={() => onStart(s)}
                className="flex min-h-9 min-w-0 flex-1 items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-muted"
              >
                <SkillIcon name={s.icon} className="shrink-0" />
                <span className="min-w-0"><span className="block truncate font-medium">{s.label}</span>
                  {s.purpose && <span className="block truncate text-xs text-muted-foreground">{s.purpose}</span>}</span>
              </button>
              <Button type="button" variant="ghost" size="icon-sm" aria-label={`${s.label} with notes`} onClick={() => onNotes(s)} className="max-md:size-11">
                <EllipsisIcon />
              </Button>
            </li>
          ))}
          {shown.length === 0 && <li className="px-2 py-3 text-sm text-muted-foreground">No skill matches.</li>}
        </ul>
      </PopoverContent>
    </Popover>
  )
}
