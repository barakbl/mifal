// The run story: three or four sentences built by the server from the run record. Each sentence links to its step
// (or, for the merge, to the Merge section).
import { cn } from '@/lib/utils'
import type { StorySentence } from '@/lib/api/types'

function scrollToMerge() {
  document.getElementById('merge')?.scrollIntoView({ block: 'start', behavior: 'smooth' })
}

export function RunStory({
  story, lead, onGotoStep,
}: { story: StorySentence[]; lead?: string | null; onGotoStep: (id: string) => void }) {
  if (story.length === 0 && !lead) return null
  return (
    <div data-testid="run-story" className="space-y-1 text-sm leading-relaxed text-muted-foreground">
      {lead && <p data-testid="run-outcome">{lead}</p>}
      {story.length > 0 && (
        <p>
          {story.map((s, i) => {
            const go = s.anchor === 'merge' ? scrollToMerge : s.step_id ? () => onGotoStep(s.step_id!) : null
            return (
              <span key={i}>
                {i > 0 && ' '}
                {go ? (
                  <button
                    type="button"
                    data-testid="run-story-link"
                    data-step={s.step_id ?? s.anchor ?? undefined}
                    onClick={go}
                    className={cn('rounded text-left text-foreground/90 underline decoration-border underline-offset-4 outline-none hover:decoration-foreground focus-visible:ring-2 focus-visible:ring-ring/50 max-md:py-1')}
                  >
                    {s.text}
                  </button>
                ) : s.text}
              </span>
            )
          })}
        </p>
      )}
    </div>
  )
}
