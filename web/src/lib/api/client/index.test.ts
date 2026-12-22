import { expect, test } from 'vitest'
import { api, qk } from '.'

const modules = import.meta.glob<Record<string, unknown>>(['./*.ts', '!./index.ts', '!./*.test.ts'], { eager: true })

/** The names in every module's `<feature>Api` / `<feature>Keys`. */
const names = (suffix: 'Api' | 'Keys') =>
  Object.values(modules).flatMap((m) => Object.entries(m).filter(([k]) => k.endsWith(suffix)).flatMap(([, v]) => Object.keys(v as object)))

test.each([['Api', api], ['Keys', qk]] as const)('every name of a feature module is in the client, and only one module has it (%s)', (suffix, all) => {
  const found = names(suffix)
  expect(found.filter((n, i) => found.indexOf(n) !== i)).toEqual([]) // a second one would silently replace the first
  expect(found.toSorted()).toEqual(Object.keys(all).toSorted())
})
