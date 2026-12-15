import { useQuery, useQueryClient } from '@tanstack/react-query'
import { createContext, useCallback, useContext, useMemo, type ReactNode } from 'react'

import { ApiError, SIGNED_OUT, TERMS_REQUIRED, api } from '../api/client'
import type { User } from '../api/types'

export type AuthState =
  | { status: 'loading' }
  | { status: 'signed_out' }
  | { status: 'offline'; error: ApiError }
  | { status: 'signed_in'; user: User; termsRequired: boolean }

interface AuthContextValue {
  state: AuthState
  refresh: () => Promise<void>
  signIn: (phone: string, password: string) => Promise<User>
  signOut: (everywhere?: boolean) => Promise<void>
  setUser: (user: User) => void
}

const AuthContext = createContext<AuthContextValue | null>(null)
const ME = ['me'] as const

interface MeResult {
  user: User | null
  termsRequired: boolean
}

async function loadMe(): Promise<MeResult> {
  let user: User
  try {
    user = await api<User>('/users/me/')
  } catch (err) {
    if (err instanceof ApiError && SIGNED_OUT.has(err.code)) return { user: null, termsRequired: false }
    throw err
  }
  // users/me/ is reachable before accepting updated terms; ask the legal endpoint what is outstanding.
  const docs = await api<{ accepted?: boolean }[]>('/legal/current/')
  return { user, termsRequired: docs.some((d) => d.accepted === false) }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const me = useQuery({ queryKey: ME, queryFn: loadMe, retry: 1, staleTime: Infinity })

  const refresh = useCallback(async () => {
    await queryClient.invalidateQueries({ queryKey: ME })
  }, [queryClient])

  // Another person's cached data must never show after a sign-in or sign-out on a shared phone.
  // The 'me' query itself is kept (its observer drives the router) and refreshed instead.
  const dropOtherData = useCallback(
    () => queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== ME[0] }),
    [queryClient],
  )

  const signIn = useCallback(
    async (phone: string, password: string) => {
      const user = await api<User>('/auth/login/', { body: { phone, password } })
      dropOtherData()
      await queryClient.refetchQueries({ queryKey: ME })
      return user
    },
    [queryClient, dropOtherData],
  )

  const signOut = useCallback(
    async (everywhere = false) => {
      try {
        await api(everywhere ? '/auth/logout-everywhere/' : '/auth/logout/', { method: 'POST' })
      } finally {
        dropOtherData()
        queryClient.setQueryData<MeResult>(ME, { user: null, termsRequired: false })
      }
    },
    [queryClient, dropOtherData],
  )

  const setUser = useCallback(
    (user: User) => queryClient.setQueryData<MeResult>(ME, (old) => ({ user, termsRequired: old?.termsRequired ?? false })),
    [queryClient],
  )

  const state: AuthState = useMemo(() => {
    if (me.data) {
      return me.data.user ? { status: 'signed_in', user: me.data.user, termsRequired: me.data.termsRequired } : { status: 'signed_out' }
    }
    if (me.error) return { status: 'offline', error: me.error as ApiError }
    return { status: 'loading' }
  }, [me.data, me.error])

  const value = useMemo(() => ({ state, refresh, signIn, signOut, setUser }), [state, refresh, signIn, signOut, setUser])
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider')
  return ctx
}

export function useUser(): User {
  const { state } = useAuth()
  if (state.status !== 'signed_in') throw new Error('useUser needs a signed-in user')
  return state.user
}

/** An API error that means the session ended, or terms must be accepted, sends the app back to the gate. */
export function isGateError(err: unknown): boolean {
  return err instanceof ApiError && (SIGNED_OUT.has(err.code) || err.code === TERMS_REQUIRED)
}
