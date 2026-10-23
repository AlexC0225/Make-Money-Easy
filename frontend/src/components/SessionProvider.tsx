import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api } from '../api'
import { isApiError } from '../api/client'
import { SessionContext } from '../lib/session'
import { clearActiveSyncRun, clearActiveUserId, setActiveUserId } from '../lib/storage'
import type { LoginPayload, UserProfile } from '../types/api'

export function SessionProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const generation = useRef(0)
  const [state, setState] = useState<{ user: UserProfile | null; status: 'checking' | 'ready' | 'error' }>({
    user: null, status: 'checking',
  })

  const clearSession = useCallback(() => {
    generation.current += 1
    clearActiveUserId()
    clearActiveSyncRun()
    queryClient.clear()
    setState({ user: null, status: 'ready' })
  }, [queryClient])

  const checkSession = useCallback(() => {
    const current = ++generation.current
    setState({ user: null, status: 'checking' })
    api.getSession().then((result) => {
      if (current !== generation.current) return
      setActiveUserId(result.active_user_id)
      setState({ user: result.user, status: 'ready' })
    }).catch((error: unknown) => {
      if (current !== generation.current) return
      if (isApiError(error) && error.status === 401) clearSession()
      else setState({ user: null, status: 'error' })
    })
  }, [clearSession])

  useEffect(() => {
    // Async verification is the only source of the initial identity.
    const timer = window.setTimeout(checkSession, 0)
    window.addEventListener('mme-session-expired', clearSession)
    return () => {
      window.clearTimeout(timer)
      generation.current += 1
      window.removeEventListener('mme-session-expired', clearSession)
    }
  }, [checkSession, clearSession])

  const login = async (payload: LoginPayload) => {
    const result = await api.loginUser(payload)
    clearSession()
    setActiveUserId(result.active_user_id)
    setState({ user: result.user, status: 'ready' })
  }

  const logout = async () => {
    await api.logoutUser()
    clearSession()
  }

  return <SessionContext.Provider value={{ ...state, login, logout, retry: checkSession }}>{children}</SessionContext.Provider>
}
