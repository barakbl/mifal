import type { PlannerQuestion } from '@/lib/api/types'

/** #1474: a question with the full shape (4 answers, the ticket's example) and an old one without the new parts. */
export function shapedQuestion(over: Partial<PlannerQuestion> = {}): PlannerQuestion {
  return {
    id: 'd2',
    where_we_are: 'The Lab gets a new test that gives the Planner fewer turns, to see if it still plans well.',
    what: 'Sometimes a side runs out of turns before its plan is finished. Today that counts as a technical error, and the ticket is left out.',
    why_matters: 'Those are the tickets where the low limit hurts. Without them a bad limit can look good.',
    question: 'What should count when a side runs out of turns?',
    options: [
      { id: 'count', label: 'Count it as a result', description: '', you_get: 'an honest test that shows when the limit is too low.', catch: 'one unlucky run counts against that side.' },
      { id: 'retry', label: 'Try once more, then count it', description: '', you_get: 'less bad luck in the result.', catch: 'it costs more and takes longer.' },
      { id: 'leave', label: 'Leave the ticket out, as today', description: '', you_get: 'only finished plans are compared.', catch: 'a limit that is too low looks better than it is.' },
      { id: 'stop', label: 'Stop the whole test', description: '', you_get: 'no money spent on a doubtful result.', catch: 'you learn nothing from this test.' },
    ],
    recommended: 'count',
    recommended_why: 'running out of turns is what this test should find.',
    reversible: true,
    change_note: 'it only affects new tests.',
    about: 'Outcome when the turn limit is reached',
    ...over,
  }
}

export function oldQuestion(over: Partial<PlannerQuestion> = {}): PlannerQuestion {
  return {
    id: 'q1', question: 'Which transport?', recommended: 'sse',
    options: [{ id: 'sse', label: 'SSE', description: 'One-way, simple.' }, { id: 'ws', label: 'WebSocket', description: 'Two-way.' }],
    ...over,
  }
}
