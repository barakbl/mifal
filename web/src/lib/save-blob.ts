/** Saves the blob as a file through a temporary link. The address is kept for a minute: iOS Safari asks before it downloads, and an
 *  address that is gone by then gives an empty file. */
export function saveBlob(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 60_000)
}
