/** Administrator officer roster & capacity management (`/admin/officers`). */

import { useState } from 'react'
import { toast } from 'sonner'

import { adminApi } from '@/api'
import { PageHeader } from '@/components/common/PageHeader'
import { ErrorState, TableSkeleton } from '@/components/common/states'
import { Alert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input, Select } from '@/components/ui/field'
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

export default function AdminOfficersPage() {
  useDocumentTitle('Officer management')
  const officersState = useAsyncData(() => adminApi.listOfficers(), [])
  const deptsState = useAsyncData(() => adminApi.listDepartments(), [])
  const [errMsg, setErrMsg] = useState<string | null>(null)
  const [capDraft, setCapDraft] = useState<Record<string, string>>({})

  const toggleAvailability = async (officerId: string, currentlyAvailable: boolean) => {
    setErrMsg(null)
    try {
      await adminApi.updateOfficer(officerId, { is_available: !currentlyAvailable })
      toast.success(currentlyAvailable ? 'Officer marked unavailable' : 'Officer marked available')
      officersState.reload()
    } catch (failure) {
      setErrMsg(failure instanceof Error ? failure.message : 'Could not update availability.')
    }
  }

  const reassignDept = async (officerId: string, departmentId: string) => {
    setErrMsg(null)
    try {
      await adminApi.updateOfficer(officerId, { department_id: departmentId })
      toast.success('Officer department updated')
      officersState.reload()
    } catch (failure) {
      setErrMsg(failure instanceof Error ? failure.message : 'Could not reassign department.')
    }
  }

  const saveCapacity = async (officerId: string, fallback: number) => {
    const parsed = Number(capDraft[officerId] ?? fallback)
    if (!Number.isFinite(parsed) || parsed < 1) {
      setErrMsg('Max active cases must be at least 1.')
      return
    }
    setErrMsg(null)
    try {
      await adminApi.updateOfficer(officerId, { max_active_cases: Math.floor(parsed) })
      toast.success('Capacity updated')
      officersState.reload()
    } catch (failure) {
      setErrMsg(failure instanceof Error ? failure.message : 'Could not update capacity.')
    }
  }

  const departments = deptsState.data?.items ?? []

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Administration"
        title="Officers & capacity"
        description="Assign officers to departments, adjust caseload limits, and toggle assignment availability."
      />

      {errMsg ? <Alert tone="danger">{errMsg}</Alert> : null}

      {officersState.isLoading ? (
        <TableSkeleton rows={6} />
      ) : officersState.error ? (
        <ErrorState error={officersState.error} onRetry={officersState.reload} />
      ) : officersState.data ? (
        <TableWrapper>
          <Table>
            <TableHead>
              <TableRow>
                <TableHeaderCell>Officer / Code</TableHeaderCell>
                <TableHeaderCell>Department</TableHeaderCell>
                <TableHeaderCell>Active load</TableHeaderCell>
                <TableHeaderCell>Max capacity</TableHeaderCell>
                <TableHeaderCell>Availability</TableHeaderCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {officersState.data.items.map((off) => (
                <TableRow key={off.officer_id}>
                  <TableCell>
                    <p className="font-medium">{off.full_name}</p>
                    <p className="text-xs text-[var(--muted-foreground)]">
                      {off.employee_code} · {off.designation ?? 'Officer'}
                    </p>
                  </TableCell>
                  <TableCell>
                    <Select
                      aria-label={`Department for ${off.employee_code}`}
                      value={off.department_id}
                      onChange={(e) => reassignDept(off.officer_id, e.target.value)}
                    >
                      {departments.map((d) => (
                        <option key={d.department_id} value={d.department_id}>
                          {d.code} — {d.name}
                        </option>
                      ))}
                    </Select>
                  </TableCell>
                  <TableCell className="tabular-nums">
                    {off.active_load} / {off.max_active_cases}
                  </TableCell>
                  <TableCell>
                    <div className="flex items-center gap-2">
                      <Input
                        type="number"
                        min={1}
                        max={500}
                        className="w-20"
                        value={capDraft[off.officer_id] ?? String(off.max_active_cases)}
                        onChange={(e) =>
                          setCapDraft((prev) => ({ ...prev, [off.officer_id]: e.target.value }))
                        }
                      />
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => saveCapacity(off.officer_id, off.max_active_cases)}
                      >
                        Save
                      </Button>
                    </div>
                  </TableCell>
                  <TableCell>
                    <div className="flex items-center gap-2">
                      <Badge tone={off.is_available ? 'success' : 'warning'}>
                        {off.is_available ? 'Available' : 'Unavailable'}
                      </Badge>
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => toggleAvailability(off.officer_id, off.is_available)}
                      >
                        Toggle
                      </Button>
                    </div>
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
