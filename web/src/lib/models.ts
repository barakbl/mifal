// The web side of the one list of models (issue #1349). `models.json` is a copy of server/src/mifal/models.json,
// kept equal by server/tests/test_models_one_list.py; no other file writes a model id.
import data from './models.json'

interface Family { current: string; label: string; short: string; note: string; price_in: number; price_out: number; older: string[] }
export const MODEL_FAMILIES = data.families as Record<'sonnet' | 'opus' | 'haiku', Family>

export const SONNET = MODEL_FAMILIES.sonnet.current
export const OPUS = MODEL_FAMILIES.opus.current
export const SONNET_LABEL = MODEL_FAMILIES.sonnet.short
export const OPUS_LABEL = MODEL_FAMILIES.opus.short
/** The id the form hints show as an example of a custom model. */
export const EXAMPLE_MODEL_ID = SONNET

/** Every id the page offers: the current one of each family, then the older ones still accepted. */
export const MODEL_PRESETS_ALL: { value: string; label: string; note: string }[] = Object.values(MODEL_FAMILIES).flatMap((f) => [
  { value: f.current, label: f.label, note: f.note },
  ...f.older.map((id) => ({ value: id, label: `Claude ${friendlyModel(id)}`, note: 'older' })),
])

/** A full model id -> its friendly name (family and version); anything else as it is. */
export function friendlyModel(model: string | null | undefined): string {
  const m = /^claude-(opus|sonnet|haiku|fable)-(\d+)-(\d+)$/.exec(model ?? '')
  return m ? `${m[1][0].toUpperCase()}${m[1].slice(1)} ${m[2]}.${m[3]}` : (model ?? '')
}
