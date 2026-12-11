import { useMutation } from '@tanstack/react-query'
import { useComposerKeys } from '@/lib/composer-keys'
import { LoaderCircleIcon, SendIcon } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { api } from '@/lib/api/client'
import type { DeployChatMessage } from '@/lib/api/types'
import { cn } from '@/lib/utils'

/** Chat with the deployment-agent about this deployment. Stateless on the server: the whole conversation is sent. */
export function DeployChat({ repo, sha, exclude }: { repo: string; sha: string; exclude: string[] }) {
  const [messages, setMessages] = useState<DeployChatMessage[]>([])
  const [text, setText] = useState('')
  const send = useMutation({
    mutationFn: (all: DeployChatMessage[]) => api.deployChat(repo, sha, all, exclude),
    onSuccess: (res) => setMessages((m) => [...m, { role: 'assistant', content: res.reply }]),
    onError: (e: Error) => toast.error('The deployment agent could not answer', { description: e.message }),
  })
  const submit = () => {
    const content = text.trim()
    if (!content || send.isPending) return
    const next: DeployChatMessage[] = [...messages, { role: 'user', content }]
    setMessages(next)
    setText('')
    send.mutate(next)
  }
  const { onKeyDown: composerKeys } = useComposerKeys(() => submit())
  return (
    <section data-testid="deploy-chat" aria-label="Chat with the deployment agent" className="space-y-3 rounded-xl border p-4">
      <h2 className="text-sm font-medium">Ask the deployment agent</h2>
      {messages.length === 0 ? (
        <p className="text-sm text-muted-foreground">Ask what a commit does, what could go wrong, or what to do before you deploy. It only reads: it never deploys.</p>
      ) : (
        <ol data-testid="deploy-chat-log" aria-live="polite" className="max-h-96 space-y-2 overflow-auto">
          {messages.map((m, i) => (
            <li key={i} data-role={m.role} className={cn('whitespace-pre-wrap break-words rounded-lg px-3 py-2 text-sm', m.role === 'user' ? 'ml-6 bg-muted' : 'mr-6 border')}>
              {m.content}
            </li>
          ))}
          {send.isPending ? <li role="status" className="flex items-center gap-2 text-sm text-muted-foreground"><LoaderCircleIcon className="size-4 motion-safe:animate-spin" aria-hidden />Thinking…</li> : null}
        </ol>
      )}
      <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); submit() }}>
        <textarea
          data-testid="deploy-chat-input"
          aria-label="Message to the deployment agent"
          rows={2}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={composerKeys}
          placeholder="Is it safe to deploy this today?"
          className="min-h-11 min-w-0 flex-1 resize-y rounded-lg border bg-background px-3 py-2 text-sm"
        />
        <Button type="submit" data-testid="deploy-chat-send" disabled={!text.trim() || send.isPending} className="max-md:min-h-11">
          <SendIcon className="size-4" aria-hidden />Send
        </Button>
      </form>
    </section>
  )
}
