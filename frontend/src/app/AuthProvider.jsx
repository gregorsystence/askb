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
    setUser(data.user)
    return data.user
  }, [])

  const logout = useCallback(async () => {
    await authApi.logout()
    tokenStore.clear()
    setUser(null)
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
