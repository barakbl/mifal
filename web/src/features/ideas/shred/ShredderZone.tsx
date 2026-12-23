import { useDroppable } from '@dnd-kit/core'
import { ShredderIcon } from 'lucide-react'
import { SHREDDER_ID } from './lib'

/** Where a note is dropped to shred it (desktop drag, an extra to the button). It is always laid out, so it is measured when a drag
 *  starts, and it only shows (and only wins the drop) while a shreddable note is dragged. A screen reader has the button instead. */
export function ShredderZone({ active }: { active: boolean }) {
  const { setNodeRef, isOver } = useDroppable({ id: SHREDDER_ID })
  return (
    <div
      ref={setNodeRef}
      aria-hidden="true"
      data-testid="shredder-zone"
      data-active={active || undefined}
      data-over={(active && isOver) || undefined}
      className="shredder-zone"
    >
      <ShredderIcon className="size-6" aria-hidden />
      <span>{isOver && active ? 'Let go!' : 'Paper shredder'}</span>
    </div>
  )
}
