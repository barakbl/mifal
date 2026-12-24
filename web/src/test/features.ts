import type { FeaturesView } from '@/lib/api/types'

/** The `GET /api/features` answer of mifal's own toggles with the given names on and the rest off. */
export function featuresOn(...on: string[]): FeaturesView {
  const names = [
    'mifal-139-skill-buttons', 'mifal-140-telegram-skills', 'mifal-141-skill-updates', 'mifal-153-brain-evidence',
    'mifal-156-followups-grouped', 'mifal-157-followups-chat', 'mifal-167-umbrellas', 'mifal-1204-challenger', 'mifal-1384-lab',
  ]
  const at = '2026-11-01T10:00:00+00:00'
  return {
    new: [],
    toggles: names.map((name) => ({
      name, description: `${name} description`, state: on.includes(name) ? 'on' : 'off', ticket: Number(name.split('-')[1]), pr: null,
      created_at: at, changed_at: at, changed_by: 'ui', declared: true, cleanup: false,
    })),
  }
}
