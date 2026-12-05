/** Role-aware home routes and small navigation helpers. */

import type { UserRole } from '@/types'

/** Where a signed-in account lands after authentication. */
export function homePathForRole(role: UserRole): string {
  if (role === 'admin') return '/admin'
  if (role === 'officer') return '/officer'
  return '/app'
}

/** The roles a given surface accepts. */
export const CITIZEN_ROLES: UserRole[] = ['citizen']
export const OFFICER_ROLES: UserRole[] = ['officer', 'admin']
export const ADMIN_ROLES: UserRole[] = ['admin']
