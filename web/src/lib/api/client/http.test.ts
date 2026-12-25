import { afterEach, describe, expect, it, vi } from 'vitest'
import { cancelConnect, connectPromptOpen, markConnected } from '@/lib/owner-connect'
import { HttpError, req } from './http'

const needed = () => new Response(JSON.stringify({ detail: 'error: only the owner can do this. next: connect', reason: 'owner_key_needed' }), { status: 401 })
const ok = () => new Response(JSON.stringify({ done: true }), { status: 200 })
const tick = () => new Promise((r) => setTimeout(r, 0))

afterEach(() => {
  cancelConnect()
  vi.restoreAllMocks()
})

describe('a write that needs the owner', () => {
  it('waits for the connect dialog and is sent once more', async () => {
    const f = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(needed()).mockResolvedValueOnce(ok())
    const p = req<{ done: boolean }>('POST', '/api/x', { a: 1 })
    await vi.waitFor(() => expect(connectPromptOpen()).toBe(true))
    expect(f).toHaveBeenCalledTimes(1)
    markConnected(false)
    await expect(p).resolves.toEqual({ done: true })
    expect(f).toHaveBeenCalledTimes(2)
    expect(f.mock.calls[1]).toEqual(f.mock.calls[0])
  })

  it('shares one dialog between several writes', async () => {
    const f = vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(needed()).mockResolvedValueOnce(needed()).mockImplementation(async () => ok())
    const a = req('POST', '/api/a')
    const b = req('PUT', '/api/b')
    await vi.waitFor(() => expect(f).toHaveBeenCalledTimes(2))
    await tick()
    markConnected(false)
    await Promise.all([a, b])
    expect(f).toHaveBeenCalledTimes(4)
  })

  it('fails with the 401 when the dialog is closed, so the caller rolls back', async () => {
    const f = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => needed())
    const p = req('POST', '/api/x')
    const caught = p.catch((e: unknown) => e)
    await vi.waitFor(() => expect(connectPromptOpen()).toBe(true))
    cancelConnect()
    const err = (await caught) as HttpError
    expect(err).toBeInstanceOf(HttpError)
    expect(err.status).toBe(401)
    expect(f).toHaveBeenCalledTimes(1)
  })

  it('never asks for a read, and not for another 401', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(needed())
    await expect(req('GET', '/api/x')).rejects.toMatchObject({ status: 401 })
    expect(connectPromptOpen()).toBe(false)
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(new Response(JSON.stringify({ detail: 'nope' }), { status: 401 }))
    await expect(req('POST', '/api/x')).rejects.toMatchObject({ status: 401 })
    expect(connectPromptOpen()).toBe(false)
  })
})
