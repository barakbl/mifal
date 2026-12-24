import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'

/** An image of the idea at full size: a dialog on a desktop, the whole screen on a phone. */
export function ImageLightbox({ src, name, onClose }: { src: string; name: string; onClose: () => void }) {
  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose() }}>
      <DialogContent className="max-md:inset-0 max-md:top-0 max-md:left-0 max-md:h-dvh max-md:max-h-none max-md:w-screen max-md:max-w-none max-md:translate-x-0 max-md:translate-y-0 max-md:rounded-none max-md:[--dialog-close-top:calc(0.5rem+var(--safe-top))] max-md:[--dialog-close-right:calc(0.5rem+var(--safe-right))] max-md:pt-[calc(1rem+var(--safe-top))] max-md:pr-[calc(1rem+var(--safe-right))] max-md:pb-[calc(1rem+var(--safe-bottom))] max-md:pl-[calc(1rem+var(--safe-left))] sm:max-w-4xl" data-testid="image-lightbox">
        <DialogTitle className="pr-10 break-words">{name}</DialogTitle>
        <DialogDescription className="sr-only">Image preview</DialogDescription>
        <img src={src} alt={name} className="mx-auto max-h-[75dvh] max-w-full rounded-lg object-contain" />
      </DialogContent>
    </Dialog>
  )
}
