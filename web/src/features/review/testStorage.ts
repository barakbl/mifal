// Tests: an in-memory localStorage (the test runtime's own one is not reliable).
export function installMemoryStorage(): Map<string, string> {
  const data = new Map<string, string>()
  const storage = {
    getItem: (k: string) => data.get(k) ?? null,
    setItem: (k: string, v: string) => void data.set(k, String(v)),
    removeItem: (k: string) => void data.delete(k),
    clear: () => data.clear(),
    key: (i: number) => [...data.keys()][i] ?? null,
    get length() { return data.size },
  }
  Object.defineProperty(window, 'localStorage', { value: storage, configurable: true })
  return data
}
