import { useId, useState } from 'react'
import { ChevronRightIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { StepFrame } from '../browser/PanelFrame'

/**
 * After a new empty project: "What are you building?" The text becomes the first message to the planner in the
 * New ticket flow (#1023). Later leaves the repo as it is.
 */
export function Kickoff({ name, onLater, onPlan }: { name: string; onLater: () => void; onPlan: (text: string) => void }) {
  const uid = useId()
  const [text, setText] = useState('')
  const ready = text.trim().length > 0
  return (
    <StepFrame
      testId="kickoff"
      onSubmit={(e) => { e.preventDefault(); if (ready) onPlan(text.trim()) }}
      eyebrow={`${name} is ready`}
      title="What are you building?"
      footer={
        <>
          <Button type="button" variant="outline" data-testid="kickoff-later" onClick={onLater} className="max-md:h-11">Later</Button>
          <Button type="submit" data-testid="kickoff-plan" disabled={!ready} className="max-md:h-11">
            Plan it<ChevronRightIcon aria-hidden />
          </Button>
        </>
      }
    >
      <p className="text-sm text-muted-foreground">Say it in a sentence or two. The planner turns it into the first ticket for {name}.</p>
      <div className="grid grid-cols-1 gap-1.5">
        <label htmlFor={`${uid}-text`} className="sr-only">What are you building?</label>
        <Textarea
          id={`${uid}-text`}
          data-testid="kickoff-text"
          rows={4}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="e.g. A pantry list that suggests recipes from what I have"
          className="text-[15px] md:text-sm"
        />
      </div>
    </StepFrame>
  )
}
