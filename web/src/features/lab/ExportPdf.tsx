import { DownloadIcon, LoaderCircleIcon } from 'lucide-react'
import { useMutation } from '@tanstack/react-query'
import { Button } from '@/components/ui/button'
import { api } from '@/lib/api/client'
import { saveBlob } from '@/lib/save-blob'
import { ErrorBox } from './ErrorBox'

/** The PDF of one experiment, made by the server from the page's own print view (docs/lab.md, "Export to PDF"). Read-only. */
export function useExportPdf(repo: string, id: number) {
  return useMutation({
    mutationFn: async () => {
      const { blob, name } = await api.labExperimentPdf(repo, id)
      saveBlob(blob, name)
    },
  })
}

type Exporting = ReturnType<typeof useExportPdf>

/** "Export to PDF", beside the number and the state. While the PDF is made it says so and cannot be pressed again. */
export function ExportButton({ exporting }: { exporting: Exporting }) {
  const busy = exporting.isPending
  return (
    <Button
      id="export-pdf"
      type="button"
      variant="outline"
      data-action="export-pdf"
      onClick={() => exporting.mutate()}
      disabled={busy}
      aria-busy={busy || undefined}
      className="ml-auto h-9 gap-1.5 px-3 max-md:h-11 pointer-coarse:h-11 md:order-last"
    >
      {busy ? <LoaderCircleIcon aria-hidden className="animate-spin" /> : <DownloadIcon aria-hidden />}
      {busy ? 'Making the PDF' : 'Export to PDF'}
    </Button>
  )
}

/** The server's words when the PDF could not be made, under the title, with Try again. */
export function ExportError({ exporting }: { exporting: Exporting }) {
  if (!exporting.error) return null
  return (
    <ErrorBox
      className="mt-4"
      title="The PDF could not be made."
      hint="Nothing was changed. Try again."
      message={exporting.error.message}
      onRetry={() => exporting.mutate()}
      retrying={exporting.isPending}
    />
  )
}
