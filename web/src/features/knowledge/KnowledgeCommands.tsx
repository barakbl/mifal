import { useMemo } from 'react'
import { BookOpenIcon } from 'lucide-react'
import { useNavigate } from 'react-router'
import { useRegisterCommands, type Command } from '@/app/commands'
import { repoPath, useCurrentRepo, useOptionalRepoId } from '@/lib/repo'

/** Registers "Go to Knowledge" in the command palette while inside a usable repo. Renders nothing. */
export function KnowledgeCommands() {
  const repo = useOptionalRepoId()
  const summary = useCurrentRepo()
  const navigate = useNavigate()
  const pending = summary?.knowledge_pending ?? 0
  const usable = !!repo && summary?.state === 'ok'
  const cmds = useMemo<Command[]>(
    () => usable
      ? [{
          id: 'nav.knowledge',
          title: pending > 0 ? `Go to Knowledge (${pending} pending)` : 'Go to Knowledge',
          group: 'Navigate',
          icon: BookOpenIcon,
          keywords: ['inbox', 'claude.md', 'memory', 'learnings', 'profile', 'verify', 'how this repo runs'],
          run: () => navigate(repoPath(repo!, '/knowledge')),
        }]
      : [],
    [usable, pending, navigate, repo],
  )
  useRegisterCommands(cmds)
  return null
}
