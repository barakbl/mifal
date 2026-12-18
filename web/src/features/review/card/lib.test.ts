import { describe, expect, it } from 'vitest'
import { causeLabel, estimateLine, optionCostLine, sendBackOption, usd } from './lib'

const est = { from_usd: 0.72, to_usd: 3.14, basis: 'history' as const, from_samples: 30, to_samples: 12, cheaper: false }
const opt = (over = {}) => ({ index: 0, label: 'Go', why: '', action: 'resume', recommended: false, ...over })

describe('review card lib', () => {
  it('labels the cause and shows no chip for other or unknown', () => {
    expect(causeLabel('skill')).toBe('Needs a stronger Coder')
    expect(causeLabel('missing_input')).toBe('Needs something from you')
    expect(causeLabel('not_doable_in_run')).toBe("Can't be done in a run")
    expect(causeLabel('environment')).toBe('Environment')
    expect(causeLabel('disagreement')).toBe('Reviewers and Coder disagree')
    expect(causeLabel('other')).toBeNull()
    expect(causeLabel(null)).toBeNull()
  })

  it('formats money with one decimal, two under ten cents', () => {
    expect(usd(0.72)).toBe('$0.7')
    expect(usd(0.04)).toBe('$0.04')
  })

  it('writes the estimate from history and from the price ratio', () => {
    expect(estimateLine(est, 'opus', 'high')).toBe('About $0.7 a round now; about $3.1 with Opus, High (from your last 12 Coder steps)')
    expect(estimateLine({ ...est, basis: 'price_ratio' }, 'opus', 'high')).toBe('About $0.7 a round now; about $3.1 with Opus, High (rough: price ratio)')
    expect(estimateLine({ ...est, from_usd: null }, 'opus', 'high')).toBeNull()
  })

  it('takes the cost line from the forecast of the recommended option, else the first bad line', () => {
    expect(optionCostLine(opt({ recommended: true }), { forecast: 'Expect within 20 min' })).toBe('Expect within 20 min')
    expect(optionCostLine(opt({ bad: ['Costs a round'] }), { forecast: 'Expect within 20 min' })).toBe('Costs a round')
    expect(optionCostLine(opt(), {})).toBeNull()
  })

  it('finds the send_back option', () => {
    expect(sendBackOption({ options: [opt(), opt({ index: 1, action: 'send_back' })] })?.index).toBe(1)
    expect(sendBackOption({})).toBeUndefined()
  })
})
