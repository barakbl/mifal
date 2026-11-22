import { render } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { useInboxKeys } from './useInboxKeys'

function Harness({ h, enabled = true, popup = false }: { h: Record<string, () => void>; enabled?: boolean; popup?: boolean }) {
  useInboxKeys(h as never, enabled)
  return <div><input aria-label="field" />{popup && <div role="listbox" />}</div>
}
const handlers = () => ({ next: vi.fn(), prev: vi.fn(), approve: vi.fn(), reject: vi.fn(), edit: vi.fn() })

describe('useInboxKeys', () => {
  it('maps j k a x e to the handlers', async () => {
    const h = handlers()
    render(<Harness h={h} />)
    await userEvent.keyboard('jkaxe')
    expect([h.next, h.prev, h.approve, h.reject, h.edit].map((f) => f.mock.calls.length)).toEqual([1, 1, 1, 1, 1])
  })
  it('stays quiet in inputs, with modifiers, with a popup open, or when disabled', async () => {
    const h = handlers()
    const { getByLabelText, rerender } = render(<Harness h={h} />)
    await userEvent.type(getByLabelText('field'), 'jkaxe')
    await userEvent.keyboard('{Meta>}a{/Meta}')
    getByLabelText('field').blur()
    rerender(<Harness h={h} popup />)
    await userEvent.keyboard('a')
    rerender(<Harness h={h} enabled={false} />)
    await userEvent.keyboard('a')
    expect(h.approve).not.toHaveBeenCalled()
    expect(h.next).not.toHaveBeenCalled()
  })
})
