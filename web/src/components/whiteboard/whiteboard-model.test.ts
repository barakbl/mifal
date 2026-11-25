import { describe, expect, it } from 'vitest'
import { BOT_COLOR, botOpsToSkeletons, MAX_BOARD_ELEMENTS, needsImage, summarizeBoard, type SceneElement } from './whiteboard-model'

const el = (id: string, type: string, extra: Partial<SceneElement> = {}): SceneElement => ({
  id, type, x: 10.4, y: 20.6, width: 100, height: 50, ...extra,
})

describe('summarizeBoard', () => {
  it('folds bound text into its shape and keeps arrow ends', () => {
    const out = summarizeBoard([
      el('a', 'rectangle', { backgroundColor: 'transparent', strokeColor: '#111' }),
      el('t', 'text', { text: 'API', containerId: 'a' }),
      el('b', 'ellipse'),
      el('ar', 'arrow', { startBinding: { elementId: 'a' }, endBinding: { elementId: 'b' } }),
    ])
    expect(out.map((e) => e.id)).toEqual(['a', 'b', 'ar'])
    expect(out[0]).toMatchObject({ text: 'API', x: 10, y: 21, color: '#111' })
    expect(out[2]).toMatchObject({ from: 'a', to: 'b' })
  })

  it('only counts strokes and pictures, and skips deleted elements', () => {
    const out = summarizeBoard([
      el('s1', 'freedraw'), el('s2', 'freedraw'), el('i', 'image'), el('x', 'rectangle', { isDeleted: true }),
    ])
    expect(out).toEqual([
      expect.objectContaining({ type: 'freedraw', count: 2 }),
      expect.objectContaining({ type: 'image', count: 1 }),
    ])
  })

  it('is capped', () => {
    const many = Array.from({ length: 400 }, (_, i) => el(`e${i}`, 'rectangle'))
    expect(summarizeBoard(many.concat(el('s', 'freedraw'))).length).toBeLessThanOrEqual(MAX_BOARD_ELEMENTS)
  })

  it('needsImage when there is freehand or a picture', () => {
    expect(needsImage([el('a', 'rectangle')])).toBe(false)
    expect(needsImage([el('a', 'image')])).toBe(true)
    expect(needsImage([el('a', 'freedraw', { isDeleted: true })])).toBe(false)
  })
})

describe('botOpsToSkeletons', () => {
  it('places shapes to the right of the existing content, in the bot colour', () => {
    const out = botOpsToSkeletons(
      [{ kind: 'rect', id: 'a', text: 'A' }, { kind: 'ellipse', id: 'b', text: 'B' }],
      [el('x', 'rectangle', { x: 0, y: 0, width: 300, height: 100 })],
    )
    expect(out).toHaveLength(2)
    for (const s of out) {
      expect(s.x as number).toBeGreaterThanOrEqual(380)
      expect(s.strokeColor).toBe(BOT_COLOR)
    }
    expect(out[0].x).not.toBe(out[1].x)
  })

  it('binds arrows between ops and prefixes ids', () => {
    const out = botOpsToSkeletons(
      [{ kind: 'rect', id: 'a' }, { kind: 'rect', id: 'b' }, { kind: 'arrow', from: 'a', to: 'b' }], [], 'p',
    )
    expect(out[0].id).toBe('p-a')
    expect(out[2]).toMatchObject({ type: 'arrow', start: { id: 'p-a' }, end: { id: 'p-b' } })
  })

  it('draws a plain arrow to an element already on the board, and drops unknown ends', () => {
    const out = botOpsToSkeletons(
      [
        { kind: 'rect', id: 'a', x: 0, y: 0, w: 100, h: 100 },
        { kind: 'arrow', from: 'a', to: 'old' },
        { kind: 'arrow', from: 'a', to: 'ghost' },
      ],
      [el('old', 'rectangle', { x: 300, y: 0, width: 100, height: 100 })],
    )
    expect(out).toHaveLength(2)
    expect(out[1]).toMatchObject({ type: 'arrow', x: 50, y: 50, points: [[0, 0], [300, 0]] })
  })

  it('keeps explicit positions', () => {
    const [s] = botOpsToSkeletons([{ kind: 'text', text: 'hi', x: 5, y: 6 }], [el('x', 'rectangle')])
    expect(s).toMatchObject({ type: 'text', x: 5, y: 6 })
  })
})
