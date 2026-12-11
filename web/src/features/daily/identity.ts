import { useCallback, useState } from 'react'

const KEY = 'mifal:daily-user'

export interface DailyUser { user_id: string; name: string }

function load(): DailyUser {
  try {
    const raw = window.localStorage.getItem(KEY)
    if (raw) {
      const u = JSON.parse(raw) as Partial<DailyUser>
      if (typeof u.user_id === 'string' && u.user_id) return { user_id: u.user_id, name: typeof u.name === 'string' ? u.name : 'You' }
    }
  } catch { /* storage blocked or corrupt: a fresh identity below */ }
  const fresh = { user_id: crypto.randomUUID(), name: 'You' }
  save(fresh)
  return fresh
}

function save(u: DailyUser) {
  try { window.localStorage.setItem(KEY, JSON.stringify(u)) } catch { /* the identity then lasts for this tab only */ }
}

/** Who "I" am in a daily: the server has no accounts, so an id chosen here and a label the person can edit. */
export function useDailyUser(): [DailyUser, (name: string) => void] {
  const [user, setUser] = useState(load)
  const rename = useCallback((name: string) => {
    setUser((u) => {
      const next = { ...u, name: name.trim().slice(0, 80) || 'You' }
      save(next)
      return next
    })
  }, [])
  return [user, rename]
}
