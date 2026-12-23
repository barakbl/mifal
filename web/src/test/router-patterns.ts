/** The router's route patterns, read from the `path:` fields of the `createBrowserRouter` call in App.tsx. */
export function routerPatterns(source: string): string[] {
  const start = source.indexOf('createBrowserRouter(')
  const out: string[] = []
  let inRepo = false
  for (const line of source.slice(start).split('\n')) {
    if (/pre-multi-repo URLs/.test(line)) inRepo = false
    if (/\bindex: true\b/.test(line) && inRepo) out.push('/r/:repo')
    const m = /\bpath: '([^']+)'/.exec(line)
    if (!m) continue
    const p = m[1]
    if (p === '/r/:repo') { inRepo = true; out.push(p); continue }
    out.push(inRepo ? `/r/:repo/${p}` : p)
  }
  return out
}
