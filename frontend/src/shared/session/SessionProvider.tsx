import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api } from '../../api'
import { isApiError } from '../../api/client'
import { SessionContext, type SessionState } from './session'
import { clearBacktestSubmissions } from '../../features/backtests/backtestSubmission'
import { clearActiveSyncRun, clearActiveUserId, setActiveUserId } from '../storage'
import type { LoginPayload } from '../../api/contracts'

const SESSION_CHANGE_KEY = 'mme-session-change'

function announceSessionChange() {
  window.localStorage.setItem(SESSION_CHANGE_KEY, crypto.randomUUID())
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const generation = useRef(0)
  const [state, setState] = useState<Pick<SessionState, 'user' | 'status' | 'localPersonalMode'>>({
    user: null, status: 'checking', localPersonalMode: false,
  })

  const clearSession = useCallback(() => {
    generation.current += 1
    clearActiveUserId()
    clearActiveSyncRun()
    clearBacktestSubmissions()
    queryClient.clear()
    setState({ user: null, status: 'ready', localPersonalMode: false })
  }, [queryClient])

  const checkSession = useCallback(() => {
    const current = ++generation.current
    setState({ user: null, status: 'checking', localPersonalMode: false })
    api.getSession().then((result) => {
      if (current !== generation.current) return
      setActiveUserId(result.active_user_id)
      setState({ user: result.user, status: 'ready', localPersonalMode: result.local_personal_mode === true })
    }).catch((error: unknown) => {
      if (current !== generation.current) return
      if (isApiError(error) && error.status === 401) clearSession()
      else setState({ user: null, status: 'error', localPersonalMode: false })
    })
  }, [clearSession])

  useEffect(() => {
    // Async verification is the only source of the initial identity.
    const timer = window.setTimeout(checkSession, 0)
    const onStorage = (event: StorageEvent) => {
      if (event.key !== SESSION_CHANGE_KEY) return
      clearSession()
      checkSession()
    }
    window.addEventListener('mme-session-expired', clearSession)
    window.addEventListener('storage', onStorage)
    return () => {
      window.clearTimeout(timer)
      generation.current += 1
      window.removeEventListener('mme-session-expired', clearSession)
      window.removeEventListener('storage', onStorage)
    }
  }, [checkSession, clearSession])

  const login = async (payload: LoginPayload) => {
    const result = await api.loginUser(payload)
    clearSession()
    setActiveUserId(result.active_user_id)
    setState({ user: result.user, status: 'ready', localPersonalMode: false })
    announceSessionChange()
  }

  const logout = async () => {
    await api.logoutUser()
    clearSession()
    announceSessionChange()
  }

  return <SessionContext.Provider value={{ ...state, login, logout, retry: checkSession }}>{children}</SessionContext.Provider>
}
