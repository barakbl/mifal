import type { Decision } from '@/lib/api/types'

/** #1128: the one label of a settled decision, in the words of the Coder's brief and the retro ('' for an old decision). */
export function settledLabel(d: Decision): string {
  switch (d.settled_by) {
    case 'owner': {
      const where = d.settled_where === 'ticket' ? ' in the ticket'
        : d.settled_where === 'github' ? (d.settled_by_login ? ` on GitHub as @${d.settled_by_login}` : ' on GitHub')
          : d.settled_where === 'manager' ? " in mifal, from the manager's offer"
            : d.settled_where === 'mifal' ? ' in mifal' : ''
      return `You answered${where}`
    }
    case 'coder_decides': return `The Coder decided (you handed it over)${d.constraint ? `: ${d.constraint}` : ''}`
    case 'skipped': return 'Skipped: the Planner chose'
    case 'planner': return `The Planner decided${d.note ? ` (${d.note})` : ''}`
    default: return ''
  }
}
