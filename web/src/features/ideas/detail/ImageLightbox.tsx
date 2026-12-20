import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'

/** An image of the idea at full size: a dialog on a desktop, the whole screen on a phone. */
export function ImageLightbox({ src, name, onClose }: { src: string; name: string; onClose: () => void }) {
  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose() }}>
      <DialogContent className="max-md:inset-0 max-md:top-0 max-md:left-0 max-md:h-dvh max-md:max-w-none max-md:translate-x-0 max-md:translate-y-0 max-md:rounded-none sm:max-w-4xl" data-testid="image-lightbox">
        <DialogTitle className="pr-10 break-words">{name}</DialogTitle>
        <DialogDescription className="sr-only">Image preview</DialogDescription>
        <img src={src} alt={name} className="mx-auto max-h-[75dvh] max-w-full rounded-lg object-contain" />
      </DialogContent>
    </Dialog>
  )
}
