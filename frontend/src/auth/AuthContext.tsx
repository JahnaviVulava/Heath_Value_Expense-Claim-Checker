import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { activateAccount, getClaimAIExplanation as apiGetClaimAIExplanation, getCurrentUser, login as apiLogin, logout as apiLogout, submitAuthenticatedClaim } from '../api/client.mjs'
import { appConfig } from '../config'
import type { ClaimAIExplanation, ClaimInput, ClaimResult } from '../types'
import { createSessionGeneration } from './sessionGeneration.mjs'

export type AuthProfile = {
  user: { id: string; email: string }
  membership: { id: string; company_id: string; company_name: string; employee_id: string | null; roles: ('EMPLOYEE'|'FINANCE'|'ADMIN')[] }
}
type AuthStatus = 'loading' | 'authenticated' | 'unauthenticated'
type AuthContextValue = {
  status: AuthStatus
  profile: AuthProfile | null
  login: (email: string, password: string) => Promise<void>
  activate: (token: string, password: string) => Promise<void>
  logout: () => Promise<void>
  submitClaim: (claim: ClaimInput) => Promise<ClaimResult>
  getClaimAIExplanation: (claimId: string) => Promise<ClaimAIExplanation>
}
const AuthContext = createContext<AuthContextValue | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>('loading')
  const [profile, setProfile] = useState<AuthProfile | null>(null)
  const restored = useRef(false)
  const generation = useRef(createSessionGeneration())

  const restore = useCallback(async () => {
    const owner = generation.current.current()
    try {
      const current = await getCurrentUser({ baseUrl: appConfig.apiBaseUrl }) as AuthProfile
      if (!generation.current.owns(owner)) return
      setProfile(current); setStatus('authenticated')
    } catch {
      if (!generation.current.owns(owner)) return
      setProfile(null); setStatus('unauthenticated')
    }
  }, [])
  useEffect(() => {
    if (restored.current) return
    restored.current = true
    void restore()
  }, [restore])

  const login = useCallback(async (email: string, password: string) => {
    const owner = generation.current.advance()
    setProfile(null); setStatus('loading')
    try {
      await apiLogin({ email, password, baseUrl: appConfig.apiBaseUrl })
      if (!generation.current.owns(owner)) return
      const current = await getCurrentUser({ baseUrl: appConfig.apiBaseUrl }) as AuthProfile
      if (!generation.current.owns(owner)) return
      setProfile(current); setStatus('authenticated')
    } catch {
      if (generation.current.owns(owner)) { setProfile(null); setStatus('unauthenticated') }
      throw new Error('Sign-in could not be completed. Please try again.')
    }
  }, [])
  const activate = useCallback((token: string, password: string) => activateAccount({ activation_token: token, password, baseUrl: appConfig.apiBaseUrl }).then(() => undefined), [])
  const logout = useCallback(async () => {
    const owner = generation.current.advance()
    setProfile(null); setStatus('unauthenticated')
    try {
      await apiLogout({ baseUrl: appConfig.apiBaseUrl, csrfCookieName: `${appConfig.authCookieName}_csrf`, csrfHeaderName: appConfig.csrfHeaderName })
    } catch (error) {
      if (!(error && typeof error === 'object' && 'status' in error && error.status === 401)) throw error
    }
    if (generation.current.owns(owner)) { setProfile(null); setStatus('unauthenticated') }
  }, [])
  const submitClaim = useCallback(async (claim: ClaimInput) => {
    const owner = generation.current.current()
    try {
      return await submitAuthenticatedClaim(claim, { baseUrl: appConfig.apiBaseUrl, csrfCookieName: `${appConfig.authCookieName}_csrf`, csrfHeaderName: appConfig.csrfHeaderName }) as ClaimResult
    } catch (error) {
      if (error && typeof error === 'object' && 'status' in error && error.status === 401 && generation.current.owns(owner)) {
        generation.current.advance()
        setProfile(null); setStatus('unauthenticated')
      }
      throw error
    }
  }, [])

  const getClaimAIExplanation = useCallback(async (claimId: string) => {
    const owner = generation.current.current()
    try {
      return await apiGetClaimAIExplanation(claimId, { baseUrl: appConfig.apiBaseUrl }) as ClaimAIExplanation
    } catch (error) {
      if (error && typeof error === 'object' && 'status' in error && error.status === 401 && generation.current.owns(owner)) {
        generation.current.advance()
        setProfile(null); setStatus('unauthenticated')
      }
      throw error
    }
  }, [])

  return <AuthContext.Provider value={{ status, profile, login, activate, logout, submitClaim, getClaimAIExplanation }}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const value = useContext(AuthContext)
  if (!value) throw new Error('useAuth must be used within AuthProvider')
  return value
}
