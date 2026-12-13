import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import {
  Drawer, DrawerContent, DrawerDescription, DrawerHeader, DrawerTitle,
} from '@/components/ui/drawer'
import { useIsMobile } from '@/hooks/use-mobile'

interface Props {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  description?: string
  /** a larger dialog on desktop (lists, long text) */
  wide?: boolean
  children: React.ReactNode
}

/** Centered dialog on desktop, bottom drawer on mobile. */
export function ResponsiveModal({ open, onOpenChange, title, description, wide, children }: Props) {
  const isMobile = useIsMobile()
  if (isMobile) {
    return (
      <Drawer open={open} onOpenChange={onOpenChange} showSwipeHandle>
        <DrawerContent className="data-[swipe-direction=down]:bottom-[var(--kb-inset,0px)]! max-h-[calc(var(--vvh,100dvh)-1.5rem)] pb-[env(safe-area-inset-bottom)]">
          <DrawerHeader className="pt-2 text-left">
            <DrawerTitle className="text-lg">{title}</DrawerTitle>
            {description && <DrawerDescription>{description}</DrawerDescription>}
          </DrawerHeader>
          <div className="min-h-0 flex-1 overflow-y-auto p-4">{children}</div>
        </DrawerContent>
      </Drawer>
    )
  }
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className={wide ? 'max-h-[90dvh] gap-5 overflow-y-auto p-5 sm:max-w-2xl' : 'max-h-[90dvh] gap-5 overflow-y-auto p-5 sm:max-w-md'}>
        <DialogHeader>
          <DialogTitle className="text-base">{title}</DialogTitle>
          {description && <DialogDescription>{description}</DialogDescription>}
        </DialogHeader>
        {children}
      </DialogContent>
    </Dialog>
  )
}
