import { memo, type CSSProperties, type KeyboardEvent, type ReactNode } from 'react'
import { useDraggable } from '@dnd-kit/core'
import { BotIcon, InboxIcon, PaperclipIcon, PencilIcon, PlusIcon, SendIcon, ShredderIcon, SparklesIcon, TerminalIcon } from 'lucide-react'
import { cn } from '@/lib/utils'
import type { Idea } from '@/lib/api/types'
import { usd } from './ai/format'
import { ago, maturityLabel, noteColor, SOURCE_LABEL, splitMarks, tilt } from './lib'
import { canShred } from './shred/lib'
import './ideas.css'

const SOURCE_ICON: Record<string, typeof SendIcon> = {
  header: PlusIcon, cli: TerminalIcon, telegram: SendIcon, run: InboxIcon, claude: BotIcon, surprise: SparklesIcon,
}

/** The words of a search marked inside `text`. */
export function Marked({ text, q }: { text: string; q: string }): ReactNode {
  if (!q.trim()) return text
  return splitMarks(text, q).map((p, i) => (p.mark ? <mark key={i}>{p.text}</mark> : p.text))
}

/** The foot of a note: source icon (not for the page), files, sketch, ticket, cost and age. */
function Foot({ idea }: { idea: Idea }) {
  const Source = SOURCE_ICON[idea.source_kind]
  const sourceName = SOURCE_LABEL[idea.source_kind] ?? idea.source_kind
  const tickets = idea.ticket_numbers ?? []
  return (
    <div className="note-foot">
      {Source && <span className="nf" role="img" aria-label={`Captured from ${sourceName}`}><Source aria-hidden /></span>}
      {(idea.file_count ?? 0) > 0 && <span className="nf" role="img" aria-label={`${idea.file_count} files`}><PaperclipIcon aria-hidden />{idea.file_count}</span>}
      {idea.has_sketch && <span className="nf" role="img" aria-label="Has a sketch"><PencilIcon aria-hidden /></span>}
      {tickets.length > 1 ? (
        <span className="nf nf-ticket">{tickets.length} tickets</span>
      ) : idea.ticket_number != null && idea.maturity === 'in_work' ? (
        <span className="nf nf-ticket">#{idea.ticket_number}{(idea.ticket_column || idea.ticket_state) ? ` · ${idea.ticket_column || idea.ticket_state}` : ''}</span>
      ) : null}
      {(idea.total_cost_usd ?? 0) > 0 && <span className="nf">{usd(idea.total_cost_usd ?? 0)}</span>}
      <span className="nf nf-age">{ago(idea.created_at)}</span>
    </div>
  )
}

/** What a note looks like, without any behavior: the board's drag overlay shows this too. */
export function NoteFace({ idea, q = '' }: { idea: Idea; q?: string }) {
  return (
    <>
      <span className="tape" aria-hidden="true" />
      {idea.ready_suggested && idea.maturity !== 'ready' && <span className="note-flag"><SparklesIcon className="size-3" aria-hidden />Ready?</span>}
      <h3 className="note-title"><Marked text={idea.title} q={q} /></h3>
      {idea.tags.length > 0 && <p className="note-tags">{idea.tags.map((t) => <span key={t}>#<Marked text={t} q={q} /></span>)}</p>}
      <Foot idea={idea} />
    </>
  )
}

interface Props {
  idea: Idea
  q?: string
  /** dragging is on (grouped by maturity, on a desktop) */
  canDrag: boolean
  isNew?: boolean
  onOpen: (idea: Idea) => void
  /** Alt + ← / →: one column to the left (-1) or right (+1) */
  onStep: (idea: Idea, dir: -1 | 1) => void
  /** the paper shredder button (not shown for a note with a ticket) */
  onShred: (idea: Idea) => void
}

/** One idea as a sticky note: click or Enter opens it; the only button is the paper shredder, a sibling of the note (never inside its role=button). Memoised, and `content-visibility: auto`, so 200 stay cheap. */
export const Note = memo(function Note({ idea, q = '', canDrag, isNew, onOpen, onStep, onShred }: Props) {
  const { attributes, listeners, setNodeRef, isDragging } = useDraggable({ id: idea.id, disabled: !canDrag })
  const onKeyDown = (e: KeyboardEvent<HTMLElement>) => {
    if (e.target !== e.currentTarget) return
    if (e.altKey && (e.key === 'ArrowLeft' || e.key === 'ArrowRight')) {
      e.preventDefault()
      if (canDrag) onStep(idea, e.key === 'ArrowLeft' ? -1 : 1)
    } else if (e.key === 'Enter' && !e.altKey) {
      e.preventDefault()
      onOpen(idea)
    }
  }
  const shreddable = canShred(idea)
  return (
    <li className="relative [contain-intrinsic-size:auto_132px] [content-visibility:auto] [&:has(:focus-visible)]:[content-visibility:visible]">
      <article
        {...attributes}
        {...listeners}
        ref={setNodeRef}
        id={`note-${idea.id}`}
        role="button"
        aria-roledescription={canDrag ? 'sticky note, drag with the mouse or press Alt and an arrow key to move' : 'sticky note'}
        aria-label={`${idea.title}, ${maturityLabel(idea.maturity)}`}
        tabIndex={0}
        data-testid="idea-card"
        data-idea-id={idea.id}
        data-maturity={idea.maturity}
        data-color={noteColor(idea.tags)}
        data-dragging={isDragging || undefined}
        data-closed={idea.maturity === 'closed' || undefined}
        data-new={isNew || undefined}
        data-static={!canDrag || undefined}
        data-shreddable={shreddable || undefined}
        style={{ '--tilt': `${tilt(idea.id)}deg` } as CSSProperties}
        className={cn('note paper touch-manipulation select-none')}
        onClick={() => onOpen(idea)}
        onKeyDown={onKeyDown}
      >
        <NoteFace idea={idea} q={q} />
      </article>
      {shreddable && (
        <button type="button" className="shred-btn" aria-label={`Shred “${idea.title}”`} onClick={() => onShred(idea)}>
          <ShredderIcon aria-hidden />
        </button>
      )}
    </li>
  )
})
