import { Button } from '@/components/ui/button'
import { TOOLS_META, type Tool } from './AiCard'
import { ACTION_BTN } from './touch'

/** On a phone: Grill me, Review and Chat under the actions; each opens that tab of the AI card, which is at the end of
 *  the page, and scrolls to it. Same 44 px as the actions. */
export function JumpBar({ active, onPick }: { active: Tool; onPick: (t: Tool) => void }) {
  return (
    <div role="group" aria-label="Jump to the AI tools" data-testid="idea-jump-bar" className="grid grid-cols-3 gap-2 lg:hidden">
      {TOOLS_META.map(({ id, label, Icon }) => (
        <Button key={id} type="button" variant="outline" aria-pressed={active === id} className={`${ACTION_BTN} px-2`} onClick={() => onPick(id)}>
          <Icon aria-hidden />{label}
        </Button>
      ))}
    </div>
  )
}
