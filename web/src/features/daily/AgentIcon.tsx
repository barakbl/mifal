import { createElement } from 'react'
import { agentIcon } from './lib'

/** The icon that hints at an agent's role. */
export function AgentIcon({ name, className }: { name: string; className?: string }) {
  return createElement(agentIcon(name), { className, 'aria-hidden': true })
}
