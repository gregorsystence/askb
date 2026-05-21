import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { authApi, onForcedLogout } from '../lib/api'
import { tokenStore } from '../lib/tokenStore'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(() => tokenStore.getUser())
  const [isBooting, setIsBooting] = useState(() => Boolean(tokenStore.getAccess()))

  useEffect(() => {
    const off = onForcedLogout(() => setUser(null))
    return off
  }, [])

  useEffect(() => {
    let cancelled = false
    async function hydrate() {
      if (!tokenStore.getAccess()) {
        setIsBooting(false)
        return
      }
      try {
        const me = await authApi.me()
        if (!cancelled) {
          setUser(me)
          tokenStore.setUser(me)
        }
      } catch {
        if (!cancelled) {
          tokenStore.clear()
          setUser(null)
        }
      } finally {
        if (!cancelled) setIsBooting(false)
      }
    }
    hydrate()
    return () => {
      cancelled = true
    }
  }, [])

  const login = useCallback(async (email, password) => {
    const data = await authApi.login(email, password)
    tokenStore.setTokens(data.access_token, data.refresh_token)
    tokenStore.setUser(data.user)
    sessionStorage.setItem('askb.sessionStartedAt', String(Date.now()))
    setUser(data.user)
    return data.user
  }, [])

  const logout = useCallback(async () => {
    await authApi.logout()
    tokenStore.clear()
    sessionStorage.removeItem('askb.sessionStartedAt')
    setUser(null)
  }, [])

  useEffect(() => {
    const interval = window.setInterval(() => {
      const startedRaw = sessionStorage.getItem('askb.sessionStartedAt')
      if (!startedRaw || !tokenStore.getAccess()) return
      const started = Number(startedRaw)
      if (!Number.isFinite(started)) return
      const elapsedMs = Date.now() - started
      if (elapsedMs >= 60 * 60 * 1000) {
        tokenStore.clear()
        sessionStorage.removeItem('askb.sessionStartedAt')
        setUser(null)
        window.location.href = '/login'
      }
    }, 60_000)
    return () => window.clearInterval(interval)
  }, [])

  const value = useMemo(
    () => ({ user, isBooting, isAuthenticated: !!user, login, logout }),
    [user, isBooting, login, logout],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) {
    throw new Error('useAuth must be used inside <AuthProvider>')
  }
  return ctx
}
