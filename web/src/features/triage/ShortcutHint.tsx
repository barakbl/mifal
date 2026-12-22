import { Kbd } from '@/components/ui/kbd'
import type { Step } from './lib'

const PICK: Record<Step, string> = { board: 'pick a board', priority: 'pick a priority', labels: 'toggle a label' }

/** Always visible: shortcuts on a desktop, the equivalent taps on a phone (no keyboard there). */
export function ShortcutHint({ step }: { step: Step }) {
  return (
    <div data-testid="triage-shortcuts">
      <p className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs text-muted-foreground max-md:hidden">
        <span className="font-medium">Shortcuts</span>
        <span><Kbd>1</Kbd>–<Kbd>9</Kbd> {PICK[step]}</span>
        <span><Kbd>Enter</Kbd> save to Backlog or continue</span>
        <span><Kbd>Shift</Kbd>+<Kbd>Enter</Kbd> save &amp; move to Ready</span>
        <span><Kbd>S</Kbd> skip</span>
        <span><Kbd>X</Kbd> close ticket</span>
        <span><Kbd>Esc</Kbd> back to the list{step === 'labels' && ' (in the label box: leave the box)'}</span>
      </p>
      <p className="text-xs text-muted-foreground md:hidden">Tap an option to pick it, then Save, or Save & Ready to start it now. Skip moves on to the next ticket; Close ticket is in the ⋯ menu.</p>
    </div>
  )
}
