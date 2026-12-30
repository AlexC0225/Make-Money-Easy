import { createContext, useContext } from 'react'
import type { LoginPayload, UserProfile } from '../../api/contracts'

export type SessionState = {
  user: UserProfile | null
  localPersonalMode: boolean
  status: 'checking' | 'ready' | 'error'
  login: (payload: LoginPayload) => Promise<void>
  logout: () => Promise<void>
  retry: () => void
}

export const SessionContext = createContext<SessionState | null>(null)

export function useSession() {
  const context = useContext(SessionContext)
  if (!context) throw new Error('SessionProvider is required')
  return context
}
