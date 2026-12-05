/** Administrator user & role management (`/admin/users`). */

import { Plus, Search } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { toast } from 'sonner'

import { adminApi } from '@/api'
import { RoleBadge } from '@/components/common/badges'
import { PageHeader } from '@/components/common/PageHeader'
import { Pagination } from '@/components/common/Pagination'
import { ErrorState, TableSkeleton } from '@/components/common/states'
import { Alert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/field'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeaderCell,
  TableRow,
  TableWrapper,
} from '@/components/ui/table'
import { formatDate } from '@/lib/format'
import { useAsyncData, useDocumentTitle } from '@/lib/hooks'
import { USER_ROLES } from '@/types'
import type { UserRole } from '@/types'

const LIMIT = 25

export default function AdminUsersPage() {
  useDocumentTitle('User management')
  const [roleFilter, setRoleFilter] = useState<'' | UserRole>('')
  const [search, setSearch] = useState('')
  const [offset, setOffset] = useState(0)
  const [actionError, setActionError] = useState<string | null>(null)

  const [email, setEmail] = useState('')
  const [fullName, setFullName] = useState('')
  const [password, setPassword] = useState('')
  const [role, setRole] = useState<UserRole>('citizen')
  const [deptId, setDeptId] = useState('')
  const [empCode, setEmpCode] = useState('')
  const [creating, setCreating] = useState(false)

  const usersState = useAsyncData(
    () =>
      adminApi.listUsers({
        role: roleFilter || undefined,
        search: search.trim() || undefined,
        limit: LIMIT,
        offset,
      }),
    [roleFilter, search, offset],
  )
  const deptsState = useAsyncData(() => adminApi.listDepartments(), [])

  const handleCreate = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setCreating(true)
    setActionError(null)
    try {
      await adminApi.createUser({
        email: email.trim(),
        full_name: fullName.trim(),
        password,
        role,
        department_id: role === 'officer' && deptId ? deptId : null,
        employee_code: role === 'officer' && deptId ? empCode.trim() : null,
      })
      setEmail('')
      setFullName('')
      setPassword('')
      setDeptId('')
      setEmpCode('')
      toast.success('Account created')
      usersState.reload()
    } catch (failure) {
      setActionError(failure instanceof Error ? failure.message : 'Could not create user.')
    } finally {
      setCreating(false)
    }
  }

  const toggleActive = async (userId: string, currentlyActive: boolean) => {
    setActionError(null)
    try {
      await adminApi.updateUser(userId, { is_active: !currentlyActive })
      toast.success(currentlyActive ? 'Account deactivated' : 'Account activated')
      usersState.reload()
    } catch (failure) {
      setActionError(failure instanceof Error ? failure.message : 'Could not update user status.')
    }
  }

  const changeRole = async (userId: string, nextRole: UserRole) => {
    setActionError(null)
    try {
      await adminApi.updateUser(userId, { role: nextRole })
      toast.success(`Role updated to ${nextRole}`)
      usersState.reload()
    } catch (failure) {
      setActionError(failure instanceof Error ? failure.message : 'Could not update role.')
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Administration"
        title="Users & roles"
        description="Manage citizen, officer, and administrator accounts. The last active administrator cannot be deactivated or demoted."
      />

      {actionError ? <Alert tone="danger">{actionError}</Alert> : null}

      <Card>
        <CardHeader>
          <CardTitle>Create user account</CardTitle>
          <CardDescription>Provision a new citizen, officer, or administrator account.</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleCreate} className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="space-y-1.5">
              <Label htmlFor="new-user-name">Full name</Label>
              <Input
                id="new-user-name"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                required
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="new-user-email">Email</Label>
              <Input
                id="new-user-email"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="new-user-pw">Password (min 8 chars)</Label>
              <Input
                id="new-user-pw"
                type="password"
                minLength={8}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="new-user-role">Role</Label>
              <Select
                id="new-user-role"
                value={role}
                onChange={(e) => setRole(e.target.value as UserRole)}
              >
                {USER_ROLES.map((r) => (
                  <option key={r} value={r}>
                    {r}
                  </option>
                ))}
              </Select>
            </div>

            {role === 'officer' ? (
              <>
                <div className="space-y-1.5">
                  <Label htmlFor="new-user-dept">Department (optional)</Label>
                  <Select
                    id="new-user-dept"
                    value={deptId}
                    onChange={(e) => setDeptId(e.target.value)}
                  >
                    <option value="">Assign later</option>
                    {(deptsState.data?.items ?? []).map((d) => (
                      <option key={d.department_id} value={d.department_id}>
                        {d.code} — {d.name}
                      </option>
                    ))}
                  </Select>
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="new-user-emp">Employee code</Label>
                  <Input
                    id="new-user-emp"
                    value={empCode}
                    placeholder="e.g. OFF-099"
                    onChange={(e) => setEmpCode(e.target.value)}
                    required={Boolean(deptId)}
                  />
                </div>
              </>
            ) : null}

            <div className="flex items-end">
              <Button type="submit" disabled={creating}>
                <Plus className="size-4" /> {creating ? 'Creating...' : 'Create account'}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      <Card>
        <CardContent className="grid gap-4 p-4 sm:grid-cols-[1fr_14rem]">
          <div className="relative">
            <Search
              className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-[var(--muted-foreground)]"
              aria-hidden
            />
            <Input
              value={search}
              className="pl-9"
              placeholder="Search by name, email, or phone"
              onChange={(e) => {
                setSearch(e.target.value)
                setOffset(0)
              }}
            />
          </div>
          <Select
            value={roleFilter}
            onChange={(e) => {
              setRoleFilter(e.target.value as '' | UserRole)
              setOffset(0)
            }}
          >
            <option value="">All roles</option>
            {USER_ROLES.map((r) => (
              <option key={r} value={r}>
                {r}
              </option>
            ))}
          </Select>
        </CardContent>
      </Card>

      {usersState.isLoading ? (
        <TableSkeleton rows={6} />
      ) : usersState.error ? (
        <ErrorState error={usersState.error} onRetry={usersState.reload} />
      ) : usersState.data ? (
        <TableWrapper>
          <Table>
            <TableHead>
              <TableRow>
                <TableHeaderCell>Name / Email</TableHeaderCell>
                <TableHeaderCell>Role</TableHeaderCell>
                <TableHeaderCell>Department / Code</TableHeaderCell>
                <TableHeaderCell>Status</TableHeaderCell>
                <TableHeaderCell>Created</TableHeaderCell>
                <TableHeaderCell>Actions</TableHeaderCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {usersState.data.items.map((u) => (
                <TableRow key={u.user_id}>
                  <TableCell>
                    <p className="font-medium">{u.full_name}</p>
                    <p className="text-xs text-[var(--muted-foreground)]">{u.email}</p>
                  </TableCell>
                  <TableCell>
                    <div className="flex items-center gap-2">
                      <RoleBadge role={u.role} />
                      <Select
                        aria-label={`Change role for ${u.email}`}
                        value={u.role}
                        onChange={(e) => changeRole(u.user_id, e.target.value as UserRole)}
                      >
                        {USER_ROLES.map((r) => (
                          <option key={r} value={r}>
                            {r}
                          </option>
                        ))}
                      </Select>
                    </div>
                  </TableCell>
                  <TableCell>
                    {u.officer_department_code
                      ? `${u.officer_department_code} (${u.employee_code ?? ''})`
                      : '—'}
                  </TableCell>
                  <TableCell>
                    <Badge tone={u.is_active ? 'success' : 'danger'}>
                      {u.is_active ? 'Active' : 'Inactive'}
                    </Badge>
                  </TableCell>
                  <TableCell>{formatDate(u.created_at)}</TableCell>
                  <TableCell>
                    <Button
                      size="sm"
                      variant={u.is_active ? 'outline' : 'default'}
                      onClick={() => toggleActive(u.user_id, u.is_active)}
                    >
                      {u.is_active ? 'Deactivate' : 'Activate'}
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          <Pagination
            total={usersState.data.total}
            limit={usersState.data.limit}
            offset={usersState.data.offset}
            onChange={setOffset}
          />
        </TableWrapper>
      ) : null}
    </div>
  )
}
