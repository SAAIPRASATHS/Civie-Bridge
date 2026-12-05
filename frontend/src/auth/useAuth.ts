import { useContext } from 'react'
import { AuthContext } from './authContextDef'
import type { AuthContextValue } from './authContextDef'

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext)
  if (context === null) {
    throw new Error('useAuth must be used within an AuthProvider')
  }
  return context
}
