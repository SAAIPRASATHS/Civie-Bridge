import { createContext } from 'react'
import type { LoginRequest, RegisterRequest, UserProfile } from '@/types'

export type AuthStatus = 'loading' | 'authenticated' | 'anonymous'

export interface AuthContextValue {
  user: UserProfile | null
  status: AuthStatus
  isAuthenticated: boolean
  login: (payload: LoginRequest) => Promise<UserProfile>
  register: (payload: RegisterRequest) => Promise<UserProfile>
  logout: () => Promise<void>
}

export const AuthContext = createContext<AuthContextValue | null>(null)
