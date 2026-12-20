/** One touch size for the action row and the jump bar: 44 px high at every width (R22). */
export const ACTION_BTN = 'h-11 min-h-11 gap-2 px-4 text-sm'
/** The same size for the small buttons inside a section (Edit, History, Upload …). */
export const SECTION_BTN = 'h-11 min-h-11 gap-1.5 px-3 text-sm md:h-9 md:min-h-9'
/** The size limit of an upload; the server answers 413 over it (server/src/mifal/ideas.py MAX_FILE_BYTES). */
export const MAX_FILE_BYTES = 10 * 1024 * 1024

export function mb(n: number): string {
  return n >= 1024 * 1024 ? `${Math.round(n / (1024 * 1024))} MB` : `${Math.max(1, Math.round(n / 1024))} KB`
}

/** The same one-line message the server sends for a file over the limit. */
export function tooLarge(size: number): string {
  return `file is ${mb(size)}; the limit is ${mb(MAX_FILE_BYTES)}. next: pick a smaller file or link to it instead`
}
