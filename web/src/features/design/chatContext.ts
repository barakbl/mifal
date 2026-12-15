// What the chat dock knows and suggests: the example prompts of a step, the context badges and the collapsed state.
import type { StepId } from './studioSteps'

export const STEP_LABEL: Record<StepId, string> = {
  brief: 'Brief', options: 'Options', build: 'Build', refine: 'Refine', approve: 'Approve', finish: 'Finish',
}

const PROMPTS: Record<StepId, string[]> = {
  brief: ['What is still unclear in the brief?', 'Which open question matters most?', 'What is still missing before Finish?'],
  options: ['How are the directions different?', 'Which direction is the safest?', 'What is still missing before Finish?'],
  build: ['What is being built right now?', 'How much of the budget will this use?', 'What is still missing before Finish?'],
  refine: ['Why is the active chip hard to see?', 'Make the save dialog shorter', 'What is still missing before Finish?', 'Compare v2 and v3'],
  approve: ['Which screens still need an approval?', 'Why is this screen not reached?', 'What is still missing before Finish?'],
  finish: ['What is still missing before Finish?', 'Which tickets will this make?', 'Which findings are carried on?'],
}

/** The example prompts for a step (Refine when the step is unknown). */
export function promptsFor(step: StepId | null | undefined): string[] {
  return PROMPTS[step ?? 'refine']
}

export interface ChatBadge { id: 'step' | 'screen' | 'element'; label: string }

/** The context the chat knows: the step, "screen · state" and the inspected element (each only when known). */
export function contextBadges(c: { step?: StepId | null; screen?: string; state?: string; element?: string | null }): ChatBadge[] {
  const out: ChatBadge[] = []
  if (c.step) out.push({ id: 'step', label: STEP_LABEL[c.step] })
  const where = [c.screen, c.state].filter(Boolean).join(' · ')
  if (where) out.push({ id: 'screen', label: where })
  if (c.element) out.push({ id: 'element', label: c.element })
  return out
}

export const STUDIO_KEY = 'mifal.design.chatCollapsed'
export const FOCUS_KEY = 'mifal.design.focusChatCollapsed'

/** Collapsed to a tab? The studio page and the focus view keep their own choice. Blocked storage means open. */
export function readCollapsed(key: string = STUDIO_KEY): boolean {
  try { return window.localStorage.getItem(key) === '1' } catch { return false }
}

export function writeCollapsed(v: boolean, key: string = STUDIO_KEY): void {
  try { window.localStorage.setItem(key, v ? '1' : '0') } catch { /* storage blocked: the dock opens again next time */ }
}
