import { FlameIcon, MessageSquareIcon, ShieldCheckIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { ACTION_BTN } from './touch'

export type Tool = 'grill' | 'review' | 'chat'

const TOOLS: { id: Tool; label: string; Icon: typeof FlameIcon }[] = [
  { id: 'grill', label: 'Grill me', Icon: FlameIcon },
  { id: 'review', label: 'Review', Icon: ShieldCheckIcon },
  { id: 'chat', label: 'Chat', Icon: MessageSquareIcon },
]

/** Grill me, Review and Chat sit under the actions (the tools themselves are #1145's); same 44 px as the action row. */
export function JumpBar({ active, onPick }: { active: Tool | null; onPick: (t: Tool) => void }) {
  return (
    <div role="group" aria-label="Jump to the AI tools" data-testid="idea-jump-bar" className="flex flex-wrap items-center gap-2">
      {TOOLS.map(({ id, label, Icon }) => (
        <Button key={id} type="button" variant="outline" aria-pressed={active === id} className={ACTION_BTN} onClick={() => onPick(id)}>
          <Icon aria-hidden />{label}
        </Button>
      ))}
    </div>
  )
}
