/** The default title of a chat report: the first heading, else the first non-empty line, with the Markdown marks off. */
export function defaultReportTitle(markdown: string): string {
  let inFence = false
  for (const raw of markdown.split('\n')) {
    const line = raw.trim()
    if (line.startsWith('```') || line.startsWith('~~~')) { inFence = !inFence; continue }
    if (!line || inFence) continue
    const text = line
      .replace(/^#{1,6}\s+/, '')
      .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
      .replace(/[`*_>#]+/g, '')
      .trim()
    if (text) return text.slice(0, 200)
  }
  return 'Report'
}

/** The first lines of what will be public (empty lines left out). */
export function previewLines(markdown: string, count = 8): string {
  return markdown.split('\n').filter((l) => l.trim()).slice(0, count).join('\n')
}
