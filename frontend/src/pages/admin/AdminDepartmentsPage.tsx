/** Administrator department directory management (`/admin/departments`). */

import { Plus } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { toast } from 'sonner'

import { adminApi } from '@/api'
import { CategoryBadge } from '@/components/common/badges'
import { PageHeader } from '@/components/common/PageHeader'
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
import { useAsyncData, useDocumentTitle } from '@/lib/hooks'
import { categoryLabel } from '@/lib/labels'
import { COMPLAINT_CATEGORIES } from '@/types'
import type { ComplaintCategory } from '@/types'

export default function AdminDepartmentsPage() {
  useDocumentTitle('Department management')
  const { data, error, isLoading, reload } = useAsyncData(() => adminApi.listDepartments(), [])

  const [code, setCode] = useState('')
  const [name, setName] = useState('')
  const [category, setCategory] = useState<ComplaintCategory>('waste_management')
  const [jurisdiction, setJurisdiction] = useState('')
  const [contactEmail, setContactEmail] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [errMsg, setErrMsg] = useState<string | null>(null)

  const handleCreate = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setSubmitting(true)
    setErrMsg(null)
    try {
      await adminApi.createDepartment({
        code: code.trim().toUpperCase(),
        name: name.trim(),
        category,
        jurisdiction: jurisdiction.trim() || null,
        contact_email: contactEmail.trim() || null,
      })
      setCode('')
      setName('')
      setJurisdiction('')
      setContactEmail('')
      toast.success('Department created')
      reload()
    } catch (failure) {
      setErrMsg(failure instanceof Error ? failure.message : 'Could not create department.')
    } finally {
      setSubmitting(false)
    }
  }

  const toggleActive = async (departmentId: string, currentlyActive: boolean) => {
    setErrMsg(null)
    try {
      await adminApi.updateDepartment(departmentId, { is_active: !currentlyActive })
      toast.success(currentlyActive ? 'Department disabled' : 'Department enabled')
      reload()
    } catch (failure) {
      setErrMsg(failure instanceof Error ? failure.message : 'Could not update department.')
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Administration"
        title="Departments"
        description="Maintain the controlled routing directory used by the routing agent and manual overrides."
      />

      {errMsg ? <Alert tone="danger">{errMsg}</Alert> : null}

      <Card>
        <CardHeader>
          <CardTitle>Add prototype department</CardTitle>
          <CardDescription>All entries are marked as prototype directory records.</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleCreate} className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            <div className="space-y-1.5">
              <Label htmlFor="dept-code">Code</Label>
              <Input
                id="dept-code"
                value={code}
                placeholder="e.g. DWN"
                onChange={(e) => setCode(e.target.value)}
                required
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="dept-name">Department name</Label>
              <Input
                id="dept-name"
                value={name}
                placeholder="e.g. Stormwater & Drainage"
                onChange={(e) => setName(e.target.value)}
                required
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="dept-cat">Category</Label>
              <Select
                id="dept-cat"
                value={category}
                onChange={(e) => setCategory(e.target.value as ComplaintCategory)}
              >
                {COMPLAINT_CATEGORIES.map((c) => (
                  <option key={c} value={c}>
                    {categoryLabel(c)}
                  </option>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="dept-jurisdiction">Jurisdiction</Label>
              <Input
                id="dept-jurisdiction"
                value={jurisdiction}
                placeholder="e.g. All Wards"
                onChange={(e) => setJurisdiction(e.target.value)}
              />
            </div>
            <div className="flex items-end">
              <Button type="submit" disabled={submitting}>
                <Plus className="size-4" /> {submitting ? 'Adding...' : 'Add department'}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      {isLoading ? (
        <TableSkeleton rows={5} />
      ) : error ? (
        <ErrorState error={error} onRetry={reload} />
      ) : data ? (
        <TableWrapper>
          <Table>
            <TableHead>
              <TableRow>
                <TableHeaderCell>Code / Name</TableHeaderCell>
                <TableHeaderCell>Category</TableHeaderCell>
                <TableHeaderCell>Jurisdiction</TableHeaderCell>
                <TableHeaderCell>Officers</TableHeaderCell>
                <TableHeaderCell>Open cases</TableHeaderCell>
                <TableHeaderCell>Status</TableHeaderCell>
                <TableHeaderCell>Actions</TableHeaderCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {data.items.map((dept) => (
                <TableRow key={dept.department_id}>
                  <TableCell>
                    <p className="font-medium">
                      {dept.code} — {dept.name}
                    </p>
                    {dept.is_prototype_data ? (
                      <Badge tone="neutral">Prototype directory</Badge>
                    ) : null}
                  </TableCell>
                  <TableCell>
                    <CategoryBadge category={dept.category} />
                  </TableCell>
                  <TableCell>{dept.jurisdiction ?? '—'}</TableCell>
                  <TableCell className="tabular-nums">{dept.officer_count}</TableCell>
                  <TableCell className="tabular-nums">{dept.open_complaint_count}</TableCell>
                  <TableCell>
                    <Badge tone={dept.is_active ? 'success' : 'danger'}>
                      {dept.is_active ? 'Active' : 'Inactive'}
                    </Badge>
                  </TableCell>
                  <TableCell>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => toggleActive(dept.department_id, dept.is_active)}
                    >
                      {dept.is_active ? 'Disable' : 'Enable'}
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableWrapper>
      ) : null}
    </div>
  )
}
