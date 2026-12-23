import { describe, expect, it } from 'vitest'
import { friendlyModel, MODEL_PRESETS_ALL, OPUS, SONNET } from './models'

describe('the list of models', () => {
  it('offers the current ids first and the older ones after', () => {
    expect(MODEL_PRESETS_ALL.map((p) => p.value)).toEqual([SONNET, 'claude-sonnet-5-5', OPUS, 'claude-opus-5-5', expect.stringContaining('haiku')])
    expect(MODEL_PRESETS_ALL[0].label).toBe('Claude Sonnet 5.6')
  })
  it('names a full id, and leaves anything else as it is', () => {
    expect(friendlyModel('claude-opus-5-5')).toBe('Opus 5.5')
    expect(friendlyModel('my-model')).toBe('my-model')
    expect(friendlyModel(null)).toBe('')
  })
})
